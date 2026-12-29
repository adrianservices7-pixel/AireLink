// SPDX-License-Identifier: GPL-3.0-or-later
using System.Collections.Concurrent;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using WinPlay.Core.Audio;

/// <summary>
/// Plays a file that FFmpeg delivers over two loopback sockets: constant frame rate
/// H.264 Annex B with AUD, and 44.1 kHz stereo S16 PCM. The audio consumed by the sender
/// is the only clock: frame n leaves when the audio position reaches n / fps.
/// Bounded queues pace FFmpeg by back-pressure, so it needs no -re.
/// </summary>
sealed class FilePlayback : IAudioSource
{
    public const int AudioRate = 44100;
    const int BlockFrames = 352, BlockBytes = BlockFrames * 4;
    // WinPlay schedules audio about 250 ms ahead and video 100 ms ahead.
    const double ReceiverSkew = 0.150;
    const double VideoLag = 0.100;   // audio waits when video is this late
    const int SendQueueLimit = 6;    // WinPlay drops (and desyncs its cipher) at 16

    readonly double _frame, _delay;
    readonly TcpListener _video = Listen(), _audio = Listen();
    readonly BlockingCollection<byte[]> _frames;
    readonly BlockingCollection<byte[]> _blocks = new(AudioRate * 3 / BlockFrames);
    readonly CancellationTokenSource _cts = new();
    readonly int _prefill;
    volatile bool _started, _videoSent;
    long _sent, _played;

    public FilePlayback(int fpsNum, int fpsDen, int syncMs)
    {
        if (fpsNum <= 0 || fpsDen <= 0 || fpsNum > 60L * fpsDen)
            throw new ArgumentOutOfRangeException(nameof(fpsNum));
        _frame = (double)fpsDen / fpsNum;
        // Positive sync delays the audio, i.e. sends the picture earlier.
        _delay = ReceiverSkew - Math.Clamp(syncMs, -1000, 1000) / 1000.0;
        _frames = new((int)Math.Ceiling(3 / _frame));
        _prefill = Math.Max(1, (int)(0.5 / _frame));
    }

    public int VideoPort => ((IPEndPoint)_video.LocalEndpoint).Port;
    public int AudioPort => ((IPEndPoint)_audio.LocalEndpoint).Port;
    public long Sent => Interlocked.Read(ref _sent);
    double Position => Interlocked.Read(ref _played) * (double)BlockFrames / AudioRate;

    static TcpListener Listen()
    {
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start(1);
        return listener;
    }

    /// <summary>Called by the audio pump in real time. It must never throw.</summary>
    public void Read(Span<short> samples)
    {
        samples.Clear();
        if (!_started || samples.Length != BlockFrames * 2) return;
        if (!_videoSent && Position > Sent * _frame + _delay + VideoLag) return;
        bool finished = _blocks.IsCompleted;
        if (_blocks.TryTake(out var block))
            System.Runtime.InteropServices.MemoryMarshal.Cast<byte, short>(block).CopyTo(samples);
        else if (!finished) return; // underrun: the clock stops, so the picture waits too
        Interlocked.Increment(ref _played);
    }

    /// <param name="push">Sends one access unit.</param>
    /// <param name="queued">Packets still waiting for the network.</param>
    /// <param name="receiverAudio">False when nothing else will call <see cref="Read"/>.</param>
    public void Run(Action<byte[]> push, Func<int> queued, bool receiverAudio, CancellationToken ct)
    {
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(ct, _cts.Token);
        var token = linked.Token;
        using var stop = token.Register(() => { _video.Stop(); _audio.Stop(); });
        Start(() => ReadVideo(token), _frames);
        Start(() => ReadAudio(token), _blocks);
        if (!receiverAudio) new Thread(() => SilentClock(token)) { IsBackground = true }.Start();

        var idle = Stopwatch.StartNew();
        while (!((_frames.Count >= _prefill || _frames.IsAddingCompleted)
                 && (_blocks.Count >= 60 || _blocks.IsAddingCompleted)))
            Wait(token, idle, 90, "SOURCE") /* probing hardware */;
        if (_frames.IsCompleted) throw new PlaybackException("SOURCE");
        _started = true;

        idle.Restart();
        while (!_frames.IsCompleted)
        {
            if (!_frames.TryTake(out var frame, 5, token))
            {
                if (idle.Elapsed.TotalSeconds > 15) throw new PlaybackException("SOURCE");
                continue;
            }
            idle.Restart();
            while (Position < Sent * _frame + _delay) Wait(token, idle, 15, "SOURCE");
            idle.Restart();
            while (queued() >= SendQueueLimit) Wait(token, idle, 10, "NETWORK");
            push(frame);
            Interlocked.Increment(ref _sent);
            idle.Restart();
        }
        _videoSent = true;
        long last = -1;
        while (!_blocks.IsCompleted)
        {
            long now = Interlocked.Read(ref _played);
            if (now != last) { last = now; idle.Restart(); }
            Wait(token, idle, 15, "SOURCE");
        }
        token.WaitHandle.WaitOne(600); // let the receiver present its buffer
    }

    static void Wait(CancellationToken ct, Stopwatch idle, int seconds, string reason)
    {
        if (ct.WaitHandle.WaitOne(2)) throw new OperationCanceledException(ct);
        if (idle.Elapsed.TotalSeconds > seconds) throw new PlaybackException(reason);
    }

    void SilentClock(CancellationToken ct)
    {
        var buffer = new short[BlockFrames * 2];
        var clock = Stopwatch.StartNew();
        long calls = 0;
        while (!ct.IsCancellationRequested)
        {
            if (calls * (double)BlockFrames / AudioRate > clock.Elapsed.TotalSeconds) Thread.Sleep(2);
            else { Read(buffer); calls++; }
        }
    }

    static void Start(Action work, BlockingCollection<byte[]> queue) =>
        new Thread(() =>
        {
            try { work(); }
            catch (Exception e) when (e is IOException or SocketException or OperationCanceledException
                or ObjectDisposedException or InvalidOperationException) { }
            finally { queue.CompleteAdding(); }
        }) { IsBackground = true }.Start();

    void ReadVideo(CancellationToken ct)
    {
        using var client = _video.AcceptTcpClient();
        using var cancel = ct.Register(client.Close);
        using var stream = client.GetStream();
        var buffer = new byte[1 << 20];
        int length = 0, scan = 4;
        ReadOnlySpan<byte> delimiter = [0, 0, 1, 9];
        while (true)
        {
            if (buffer.Length - length < 65536)
            {
                if (buffer.Length >= 1 << 25) throw new IOException("Access unit too large");
                Array.Resize(ref buffer, buffer.Length * 2);
            }
            int read = stream.Read(buffer, length, 65536);
            if (read == 0) break;
            length += read;
            int start = 0;
            while (scan < length)
            {
                int found = buffer.AsSpan(scan, length - scan).IndexOf(delimiter);
                if (found < 0) break;
                int at = scan + found;
                int end = buffer[at - 1] == 0 ? at - 1 : at;
                if (end > start) _frames.Add(buffer[start..end], ct);
                start = end;
                scan = at + 4;
            }
            if (start > 0)
            {
                Buffer.BlockCopy(buffer, start, buffer, 0, length - start);
                length -= start;
                scan -= start;
            }
            scan = Math.Max(scan, length - 3); // a delimiter may straddle two reads
            scan = Math.Max(scan, 4);
        }
        if (length > 0) _frames.Add(buffer[..length], ct);
    }

    void ReadAudio(CancellationToken ct)
    {
        using var client = _audio.AcceptTcpClient();
        using var cancel = ct.Register(client.Close);
        using var stream = client.GetStream();
        while (true)
        {
            var block = new byte[BlockBytes];
            int read = stream.ReadAtLeast(block, BlockBytes, throwOnEndOfStream: false);
            if (read == 0) return;
            _blocks.Add(block, ct); // a short last block keeps its zero padding
            if (read < BlockBytes) return;
        }
    }

    public void Dispose()
    {
        _started = false;
        _cts.Cancel();
        _video.Stop();
        _audio.Stop();
    }
}

sealed class PlaybackException(string reason) : Exception(reason);
