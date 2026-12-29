// SPDX-License-Identifier: GPL-3.0-or-later
using System.Net;
using System.Reflection;
using WinPlay.Core.Audio;
using WinPlay.Core.Hap;
using WinPlay.Core.Mirror;

return await MirrorWorker.Run(args);

public static class MirrorWorker
{
public static int Entry(IntPtr value, int length)
{
    try {
        var json = System.Runtime.InteropServices.Marshal.PtrToStringUTF8(value, length)!;
        var argv = System.Text.Json.JsonSerializer.Deserialize<string[]>(json)!;
        return Run(argv).GetAwaiter().GetResult();
    } catch(Exception) {return 12;}
}
public static async Task<int> Run(string[] args)
{
if (args.Length != 5) return 2;
var stage = "OPEN";
var probe = args[4].StartsWith("check-");
var file = args[4] == "file";
var sound = file || args[4] is "sound" or "check-sound";
try
{
    var address = IPAddress.Parse(args[0]);
    var port = int.Parse(args[1]);
    var store = new CredentialStore(Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "AireLink", "mirror.dat"));
    var credentials = store.Load(args[2]);
    if (credentials == null)
    {
        if (probe) {Console.WriteLine("UNPAIRED"); return 3;}
        stage="PIN";
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(100));
        using var pairing = await ReceiverPairing.BeginAsync(address, port, timeout.Token);
        Console.WriteLine("PIN");
        var pin = await Console.In.ReadLineAsync(timeout.Token);
        if (string.IsNullOrWhiteSpace(pin)) return 3;
        credentials = await pairing.FinishAsync(pin, timeout.Token);
        if (args[3] == "save") store.Save(args[2], credentials);
    }
    stage="OPEN";
    var lost = false;
    void Advance(string detail)
    {
        if(detail.StartsWith("data channel closed")) lost=true;
        if(detail.StartsWith("pair-verify")) stage="VERIFY";
        if(detail.StartsWith("FairPlay SAP")) stage="SESSION";
        if(detail.StartsWith("SETUP (video")) stage="STREAM";
        if(detail.StartsWith("video data port")) stage="DATA";
        if(detail.StartsWith("RECORD")) stage="RECORD";
    }
    using var connect = new CancellationTokenSource(TimeSpan.FromSeconds(18));
    await using var session = await MirrorSession.ConnectAsync(address, port, credentials,
        stageChanged: Advance, ct: connect.Token, withAudio: sound);
    if(probe) {
        Console.WriteLine($"READY {session.ReceiverDisplayWidth} {session.ReceiverDisplayHeight} {(session.HasAudio ? 1 : 0)}");
        return 0;
    }
    stage="AUDIO";
    await using var source = new Frames();
    LoopbackAudioSource? audio=null;
    if(session.HasAudio && sound && !file) {
        try {audio=new LoopbackAudioSource();}
        catch (Exception e) when(e is System.Runtime.InteropServices.COMException or InvalidOperationException or ArgumentException) {audio=null;}
    }
    stage="VIDEO";
    Console.WriteLine($"READY {session.ReceiverDisplayWidth} {session.ReceiverDisplayHeight} {((file ? session.HasAudio : audio != null) ? 1 : 0)}{(file ? " 2" : "")}"); // 2: file protocol
    using var reader = new BinaryReader(Console.OpenStandardInput());
    source.Width = reader.ReadInt32();
    source.Height = reader.ReadInt32();
    if(file) {
        stage="FILE";
        if(source.Width<=0 || source.Height<=0) return 0; // stopped before playing
        await PlayFile(session, source, reader, () => lost);
        return 0;
    }
    await session.StartStreamingAsync(source, audio);
    var clock = System.Diagnostics.Stopwatch.StartNew();
    while (true)
    {
        var size = reader.ReadInt32();
        if (size == 0) break;
        if (size < 0 || size > 16777216) return 4;
        var data = reader.ReadBytes(size);
        if (data.Length != size) break;
        source.Push(data);
        if (clock.ElapsedMilliseconds >= 500)
        {
            Console.WriteLine($"SENT {session.FramesSent}");
            clock.Restart();
        }
    }
    // MirrorSession.DisposeAsync owns audio, stops the sender and sends TEARDOWN.
    return 0;
}
catch (Exception e)
{
    var reason=e switch {
        PlaybackException => e.Message,
        OperationCanceledException or TimeoutException => "TIMEOUT",
        System.Net.Sockets.SocketException => "SOCKET",
        _ => e.GetType().Name
    };
    Console.WriteLine($"ERROR {stage} {reason}");
    return 1;
}

    }

    static async Task PlayFile(MirrorSession session, Frames source, BinaryReader reader, Func<bool> lost)
    {
        // WinPlay drops the oldest packet when its queue fills, which breaks the frame
        // cipher sequence. Watch the queue of the pinned commit and wait instead.
        var queue = typeof(MirrorSession)
            .GetField("_sendQueue", BindingFlags.Instance | BindingFlags.NonPublic)?
            .GetValue(session) as System.Collections.ICollection
            ?? throw new PlaybackException("VERSION");
        var fpsNum = reader.ReadInt32();
        var fpsDen = reader.ReadInt32();
        var sync = reader.ReadInt32();
        using var playback = new FilePlayback(fpsNum, fpsDen, sync);
        using var stop = new CancellationTokenSource();
        Console.WriteLine($"PORTS {playback.VideoPort} {playback.AudioPort}");
        // Any further input, or a closed pipe, means stop.
        _ = Task.Run(() => {
            try { reader.ReadInt32(); }
            catch (Exception e) when (e is IOException or ObjectDisposedException) { }
            finally { try { stop.Cancel(); } catch (ObjectDisposedException) { } }
        });
        await session.StartStreamingAsync(source, session.HasAudio ? playback : null);
        var run = Task.Factory.StartNew(() => playback.Run(
            data => { if(lost()) throw new PlaybackException("NETWORK"); source.Push(data); },
            () => queue.Count, session.HasAudio, stop.Token), TaskCreationOptions.LongRunning);
        while (!run.IsCompleted)
        {
            await Task.WhenAny(run, Task.Delay(500));
            Console.WriteLine($"SENT {playback.Sent}");
        }
        try { await run; }
        catch (OperationCanceledException) { return; }
        Console.WriteLine("DONE");
    }
}

sealed class Frames : IH264VideoSource
{
    public int Width { get; set; }
    public int Height { get; set; }
    public event Action<ReadOnlyMemory<byte>,bool>? FrameEncoded;
    public void Push(byte[] data) =>
        FrameEncoded?.Invoke(data,H264.ContainsKeyframe(H264.SplitAnnexB(data)));
    public void Configure(int width, int height) {}
    public Task StartAsync(CancellationToken ct) => Task.CompletedTask;
    public void RequestKeyframe() {} // The encoder emits recurring IDRs.
    public ValueTask DisposeAsync() => ValueTask.CompletedTask;
}
