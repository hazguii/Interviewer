// audiotap — native audio helper for Interviewer (macOS 14.2+).
//
//   audiotap devices [--watch]
//       Prints the audio devices as one JSON line; with --watch, prints a new line
//       every time a device is plugged/unplugged or the default device changes.
//
//   audiotap record --dir DIR [--mic UID|default|none] [--system tap|none|UID] [--output UID|default]
//       Records your microphone to DIR/me.caf and the call audio to DIR/them.caf.
//       --system tap  captures everything the Mac plays (Teams, WhatsApp, Meet...) through a
//                     private Core Audio process tap: no virtual device, nothing changes for
//                     the other apps, and you keep hearing the call normally.
//       --system UID  records another input device instead (e.g. BlackHole).
//       Prints "ready", then "level <me> <them>" ~8 times per second.
//       Stops cleanly on SIGINT/SIGTERM or when stdin is closed, then prints "stopped".

import AVFoundation
import CoreAudio
import Foundation

setvbuf(stdout, nil, _IOLBF, 0)

func emit(_ s: String) { print(s); fflush(stdout) }
func fail(_ s: String) -> Never { FileHandle.standardError.write((s + "\n").data(using: .utf8)!); exit(1) }

// MARK: - Core Audio property helpers

func getProp<T>(_ obj: AudioObjectID, _ sel: AudioObjectPropertySelector,
                _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal, _ value: inout T) -> OSStatus {
    var addr = AudioObjectPropertyAddress(mSelector: sel, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    var size = UInt32(MemoryLayout<T>.size)
    return AudioObjectGetPropertyData(obj, &addr, 0, nil, &size, &value)
}

func stringProp(_ obj: AudioObjectID, _ sel: AudioObjectPropertySelector) -> String? {
    var addr = AudioObjectPropertyAddress(mSelector: sel, mScope: kAudioObjectPropertyScopeGlobal,
                                          mElement: kAudioObjectPropertyElementMain)
    var size = UInt32(MemoryLayout<CFString?>.size)
    var value: Unmanaged<CFString>?
    guard AudioObjectGetPropertyData(obj, &addr, 0, nil, &size, &value) == noErr, let v = value else { return nil }
    return v.takeRetainedValue() as String
}

func allDevices() -> [AudioObjectID] {
    var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices,
                                          mScope: kAudioObjectPropertyScopeGlobal,
                                          mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size)
    var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
    AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids)
    return ids
}

func channelCount(_ dev: AudioObjectID, _ scope: AudioObjectPropertyScope) -> Int {
    var addr = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreamConfiguration, mScope: scope,
                                          mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(dev, &addr, 0, nil, &size) == noErr, size > 0 else { return 0 }
    let raw = UnsafeMutableRawPointer.allocate(byteCount: Int(size), alignment: 16)
    defer { raw.deallocate() }
    guard AudioObjectGetPropertyData(dev, &addr, 0, nil, &size, raw) == noErr else { return 0 }
    let list = UnsafeMutableAudioBufferListPointer(raw.assumingMemoryBound(to: AudioBufferList.self))
    return list.reduce(0) { $0 + Int($1.mNumberChannels) }
}

func defaultDevice(_ sel: AudioObjectPropertySelector) -> AudioObjectID {
    var id = AudioObjectID(kAudioObjectUnknown)
    _ = getProp(AudioObjectID(kAudioObjectSystemObject), sel, kAudioObjectPropertyScopeGlobal, &id)
    return id
}

func deviceID(forUID uid: String) -> AudioObjectID? {
    allDevices().first { stringProp($0, kAudioDevicePropertyDeviceUID) == uid }
}

func transportName(_ dev: AudioObjectID) -> String {
    var t: UInt32 = 0
    _ = getProp(dev, kAudioDevicePropertyTransportType, kAudioObjectPropertyScopeGlobal, &t)
    switch t {
    case kAudioDeviceTransportTypeBuiltIn: return "builtin"
    case kAudioDeviceTransportTypeUSB: return "usb"
    case kAudioDeviceTransportTypeBluetooth, kAudioDeviceTransportTypeBluetoothLE: return "bluetooth"
    case kAudioDeviceTransportTypeVirtual: return "virtual"
    case kAudioDeviceTransportTypeAggregate: return "aggregate"
    case kAudioDeviceTransportTypeContinuityCaptureWired, kAudioDeviceTransportTypeContinuityCaptureWireless:
        return "continuity"
    default: return "other"
    }
}

// MARK: - devices

func devicesJSON() -> String {
    let defIn = defaultDevice(kAudioHardwarePropertyDefaultInputDevice)
    let defOut = defaultDevice(kAudioHardwarePropertyDefaultOutputDevice)
    var inputs: [[String: Any]] = [], outputs: [[String: Any]] = []
    for d in allDevices() {
        guard let uid = stringProp(d, kAudioDevicePropertyDeviceUID),
              let name = stringProp(d, kAudioObjectPropertyName) else { continue }
        let entry: [String: Any] = ["uid": uid, "name": name, "transport": transportName(d)]
        if channelCount(d, kAudioObjectPropertyScopeInput) > 0 {
            var e = entry; e["default"] = (d == defIn); inputs.append(e)
        }
        if channelCount(d, kAudioObjectPropertyScopeOutput) > 0 {
            var e = entry; e["default"] = (d == defOut); outputs.append(e)
        }
    }
    let data = try! JSONSerialization.data(withJSONObject: ["inputs": inputs, "outputs": outputs])
    return String(data: data, encoding: .utf8)!
}

func runDevices(watch: Bool) -> Never {
    emit(devicesJSON())
    guard watch else { exit(0) }
    var last = ""
    let changed: AudioObjectPropertyListenerBlock = { _, _ in
        // Coalesce bursts of notifications (a headset fires several).
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
            let now = devicesJSON()
            if now != last { last = now; emit(now) }
        }
    }
    for sel in [kAudioHardwarePropertyDevices, kAudioHardwarePropertyDefaultInputDevice,
                kAudioHardwarePropertyDefaultOutputDevice] {
        var addr = AudioObjectPropertyAddress(mSelector: sel, mScope: kAudioObjectPropertyScopeGlobal,
                                              mElement: kAudioObjectPropertyElementMain)
        AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &addr, DispatchQueue.main, changed)
    }
    last = devicesJSON()
    watchStdinThenExit {}
    dispatchMain()
}

// MARK: - levels

final class Level {
    private var value: Float = 0
    private let lock = NSLock()
    func push(_ buf: AVAudioPCMBuffer) {
        guard let ch = buf.floatChannelData, buf.frameLength > 0 else { return }
        var peak: Float = 0
        for c in 0..<Int(buf.format.channelCount) {
            let p = ch[c]
            for i in 0..<Int(buf.frameLength) { peak = max(peak, abs(p[i])) }
        }
        lock.lock(); value = max(value, peak); lock.unlock()
    }
    func take() -> Float { lock.lock(); defer { value = 0; lock.unlock() }; return value }
}

// MARK: - input-device recorder (microphone, or a virtual device such as BlackHole)
// Reads the device directly with a Core Audio IOProc: no change to the system default input,
// works for any device the user picks (built-in, USB, Bluetooth headset, iPhone...).

final class InputRecorder {
    var devID: AudioObjectID
    var procID: AudioDeviceIOProcID?
    var file: AVAudioFile?
    let level = Level()

    init(deviceUID: String?, url: URL) throws {
        let dev = deviceUID.flatMap(deviceID(forUID:)) ?? defaultDevice(kAudioHardwarePropertyDefaultInputDevice)
        guard dev != kAudioObjectUnknown, channelCount(dev, kAudioObjectPropertyScopeInput) > 0 else {
            throw NSError(domain: "audiotap", code: 1,
                          userInfo: [NSLocalizedDescriptionKey: "Input device not found: \(deviceUID ?? "default")"])
        }
        devID = dev
        var asbd = AudioStreamBasicDescription()
        var st = getProp(dev, kAudioDevicePropertyStreamFormat, kAudioObjectPropertyScopeInput, &asbd)
        guard st == noErr, let fmt = AVAudioFormat(streamDescription: &asbd) else {
            throw NSError(domain: "audiotap", code: Int(st),
                          userInfo: [NSLocalizedDescriptionKey: "Cannot read input format (\(st))"])
        }
        file = try AVAudioFile(forWriting: url, settings: fmt.settings,
                               commonFormat: .pcmFormatFloat32, interleaved: fmt.isInterleaved)
        st = AudioDeviceCreateIOProcIDWithBlock(&procID, dev, nil) { [weak self] _, inData, _, _, _ in
            guard let self else { return }
            // Keep only the first input stream (the one described by `fmt`).
            let src = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: inData))
            guard src.count > 0 else { return }
            let expected = fmt.isInterleaved ? 1 : Int(fmt.channelCount)
            let list = AudioBufferList.allocate(maximumBuffers: expected)
            defer { free(list.unsafeMutablePointer) }
            for i in 0..<min(expected, src.count) { list[i] = src[i] }
            guard src.count >= expected,
                  let buf = AVAudioPCMBuffer(pcmFormat: fmt, bufferListNoCopy: list.unsafePointer, deallocator: nil)
            else { return }
            try? self.file?.write(from: buf)
            self.level.push(buf)
        }
        guard st == noErr else {
            throw NSError(domain: "audiotap", code: Int(st),
                          userInfo: [NSLocalizedDescriptionKey: "Cannot open input device (\(st))"])
        }
    }
    func start() throws {
        let st = AudioDeviceStart(devID, procID)
        if st != noErr { throw NSError(domain: "audiotap", code: Int(st), userInfo: [NSLocalizedDescriptionKey:
            "Cannot start microphone (\(st)). Check System Settings > Privacy & Security > Microphone."]) }
    }
    func stop() {
        if let procID { AudioDeviceStop(devID, procID); AudioDeviceDestroyIOProcID(devID, procID) }
        procID = nil
        file = nil
    }
}

// MARK: - system audio recorder (Core Audio process tap, macOS 14.2+)

@available(macOS 14.2, *)
final class SystemTapRecorder {
    var tapID = AudioObjectID(kAudioObjectUnknown)
    var aggID = AudioObjectID(kAudioObjectUnknown)
    var procID: AudioDeviceIOProcID?
    var file: AVAudioFile?
    let level = Level()
    let queue = DispatchQueue(label: "tap.write")

    init(outputUID: String?, url: URL) throws {
        let desc = CATapDescription(stereoGlobalTapButExcludeProcesses: [])
        desc.uuid = UUID()
        desc.isPrivate = true          // invisible to every other app
        desc.muteBehavior = .unmuted   // you keep hearing the call
        var st = AudioHardwareCreateProcessTap(desc, &tapID)
        guard st == noErr else { throw NSError(domain: "audiotap", code: Int(st),
            userInfo: [NSLocalizedDescriptionKey: "Cannot create system audio tap (\(st)). "
                       + "Allow Interviewer in System Settings > Privacy & Security > Screen & System Audio Recording."]) }

        var asbd = AudioStreamBasicDescription()
        st = getProp(tapID, kAudioTapPropertyFormat, kAudioObjectPropertyScopeGlobal, &asbd)
        guard st == noErr, let fmt = AVAudioFormat(streamDescription: &asbd) else {
            throw NSError(domain: "audiotap", code: Int(st), userInfo: [NSLocalizedDescriptionKey: "Cannot read tap format"])
        }

        let outDev = outputUID.flatMap(deviceID(forUID:)) ?? defaultDevice(kAudioHardwarePropertyDefaultOutputDevice)
        guard let outUID = stringProp(outDev, kAudioDevicePropertyDeviceUID) else {
            throw NSError(domain: "audiotap", code: 3, userInfo: [NSLocalizedDescriptionKey: "No output device"])
        }
        let agg: [String: Any] = [
            kAudioAggregateDeviceNameKey: "Interviewer Tap",
            kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceMainSubDeviceKey: outUID,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceIsStackedKey: false,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: outUID]],
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapDriftCompensationKey: true,
                                               kAudioSubTapUIDKey: desc.uuid.uuidString]],
        ]
        st = AudioHardwareCreateAggregateDevice(agg as CFDictionary, &aggID)
        guard st == noErr else { throw NSError(domain: "audiotap", code: Int(st),
            userInfo: [NSLocalizedDescriptionKey: "Cannot create capture device (\(st))"]) }

        file = try AVAudioFile(forWriting: url, settings: fmt.settings,
                               commonFormat: .pcmFormatFloat32, interleaved: fmt.isInterleaved)
        st = AudioDeviceCreateIOProcIDWithBlock(&procID, aggID, nil) { [weak self] _, inData, _, _, _ in
            guard let self,
                  let buf = AVAudioPCMBuffer(pcmFormat: fmt, bufferListNoCopy: inData, deallocator: nil) else { return }
            try? self.file?.write(from: buf)
            self.level.push(buf)
        }
        guard st == noErr else { throw NSError(domain: "audiotap", code: Int(st),
            userInfo: [NSLocalizedDescriptionKey: "Cannot start capture (\(st))"]) }
    }

    func start() throws {
        let st = AudioDeviceStart(aggID, procID)
        if st != noErr { throw NSError(domain: "audiotap", code: Int(st),
            userInfo: [NSLocalizedDescriptionKey: "Cannot start capture (\(st))"]) }
    }

    func stop() {
        if let procID { AudioDeviceStop(aggID, procID); AudioDeviceDestroyIOProcID(aggID, procID) }
        procID = nil
        file = nil
        if aggID != kAudioObjectUnknown { AudioHardwareDestroyAggregateDevice(aggID) }
        if tapID != kAudioObjectUnknown { AudioHardwareDestroyProcessTap(tapID) }
        aggID = AudioObjectID(kAudioObjectUnknown); tapID = AudioObjectID(kAudioObjectUnknown)
    }
}

// MARK: - record

func watchStdinThenExit(_ onEOF: @escaping () -> Void) {
    // When the parent app quits (or closes our stdin), stop cleanly instead of running forever.
    Thread.detachNewThread {
        while let _ = readLine(strippingNewline: true) {}
        DispatchQueue.main.async { onEOF(); exit(0) }
    }
}

var keepAlive: [Any] = []

func runRecord(_ args: [String: String]) -> Never {
    guard let dir = args["dir"] else { fail("--dir is required") }
    let dirURL = URL(fileURLWithPath: dir, isDirectory: true)
    try? FileManager.default.createDirectory(at: dirURL, withIntermediateDirectories: true)

    let micArg = args["mic"] ?? "default"
    let sysArg = args["system"] ?? "tap"
    let outArg = args["output"].flatMap { $0 == "default" ? nil : $0 }

    var mic: InputRecorder?
    var sysInput: InputRecorder?
    var sysTap: AnyObject?
    var stopFns: [() -> Void] = []

    do {
        if micArg != "none" {
            mic = try InputRecorder(deviceUID: micArg == "default" ? nil : micArg,
                                    url: dirURL.appendingPathComponent("me.caf"))
        }
        if sysArg == "tap" {
            guard #available(macOS 14.2, *) else { fail("System audio capture needs macOS 14.2 or later") }
            let t = try SystemTapRecorder(outputUID: outArg, url: dirURL.appendingPathComponent("them.caf"))
            sysTap = t
            try t.start(); stopFns.append { t.stop() }
        } else if sysArg != "none" {
            sysInput = try InputRecorder(deviceUID: sysArg, url: dirURL.appendingPathComponent("them.caf"))
            try sysInput!.start(); stopFns.append { sysInput?.stop() }
        }
        if let m = mic { try m.start(); stopFns.append { m.stop() } }
    } catch {
        stopFns.forEach { $0() }
        fail("error: \(error.localizedDescription)")
    }
    keepAlive = [mic as Any, sysInput as Any, sysTap as Any]

    var stopped = false
    let stopAll = {
        if stopped { return }
        stopped = true
        stopFns.forEach { $0() }
        emit("stopped")
    }

    signal(SIGINT, SIG_IGN); signal(SIGTERM, SIG_IGN)
    for sig in [SIGINT, SIGTERM] {
        let src = DispatchSource.makeSignalSource(signal: sig, queue: .main)
        src.setEventHandler { stopAll(); exit(0) }
        src.resume()
        keepAlive.append(src)
    }
    watchStdinThenExit { stopAll() }

    let timer = DispatchSource.makeTimerSource(queue: .main)
    timer.schedule(deadline: .now() + 0.125, repeating: 0.125)
    timer.setEventHandler {
        var them: Float = 0
        if #available(macOS 14.2, *), let t = sysTap as? SystemTapRecorder { them = t.level.take() }
        if let s = sysInput { them = s.level.take() }
        let me = mic?.level.take() ?? 0
        emit(String(format: "level %.4f %.4f", me, them))
    }
    timer.resume()
    keepAlive.append(timer)

    emit("ready")
    dispatchMain()
}

// MARK: - main

let argv = Array(CommandLine.arguments.dropFirst())
guard let cmd = argv.first else { fail("usage: audiotap devices [--watch] | record --dir DIR [--mic UID] [--system tap|none|UID] [--output UID]") }
var opts: [String: String] = [:]
var i = 1
while i < argv.count {
    let a = argv[i]
    if a.hasPrefix("--") {
        let key = String(a.dropFirst(2))
        if i + 1 < argv.count, !argv[i + 1].hasPrefix("--") { opts[key] = argv[i + 1]; i += 2 } else { opts[key] = "1"; i += 1 }
    } else { i += 1 }
}

switch cmd {
case "devices": runDevices(watch: opts["watch"] != nil)
case "record": runRecord(opts)
default: fail("unknown command \(cmd)")
}
