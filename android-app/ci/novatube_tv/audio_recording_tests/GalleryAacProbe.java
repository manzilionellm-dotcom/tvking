package com.example.tv_king.novatube;

import android.media.MediaCodec;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.media.MediaMuxer;
import android.os.Looper;
import android.os.SystemClock;
import java.io.DataInputStream;
import java.io.FileInputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONObject;

/** Sonde des API Android employées par le convertisseur de la galerie. */
public class GalleryAacProbe {
    private static final GalleryExportPolicy POLICY = GalleryExportPolicy.INSTANCE;

    private static JSONObject remux(String source, String output, boolean fix) throws Exception {
        MediaExtractor in = new MediaExtractor();
        MediaMuxer out = new MediaMuxer(output, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
        JSONObject result = new JSONObject();
        try {
            in.setDataSource(source);
            List<Integer> map = new ArrayList<>();
            int audio = -1;
            boolean markedAdts = false;
            for (int i = 0; i < in.getTrackCount(); i++) {
                MediaFormat format = in.getTrackFormat(i);
                if (format.getString(MediaFormat.KEY_MIME).startsWith("audio/")) {
                    audio = i;
                    markedAdts = format.containsKey(MediaFormat.KEY_IS_ADTS) && format.getInteger(MediaFormat.KEY_IS_ADTS) != 0;
                    result.put("inputAudioFormat", format.toString());
                    if (fix && markedAdts) format.setInteger(MediaFormat.KEY_IS_ADTS, 0);
                }
                map.add(out.addTrack(format));
                in.selectTrack(i);
            }
            byte[] head = new byte[564];
            try (DataInputStream src = new DataInputStream(new FileInputStream(source))) { src.readFully(head); }
            boolean ts = POLICY.transportStreamOffset(head) != null;
            int audioBatches = 0, adtsBatches = 0, groupedBatches = 0, outputAudioSamples = 0;
            ByteBuffer data = ByteBuffer.allocate(4 * 1024 * 1024);
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            out.start();
            while (true) {
                data.clear();
                int size = in.readSampleData(data, 0);
                if (size < 0) break;
                int inputTrack = in.getSampleTrackIndex();
                int flags = (in.getSampleFlags() & MediaExtractor.SAMPLE_FLAG_SYNC) != 0 ? MediaCodec.BUFFER_FLAG_KEY_FRAME : 0;
                long pts = in.getSampleTime();
                List<GalleryExportPolicy.AdtsFrame> units = null;
                if (inputTrack == audio) {
                    audioBatches++;
                    if (markedAdts || ts && POLICY.adtsSync(data, 0, size)) {
                        units = POLICY.adtsFrames(data, size);
                        if (units == null) throw new IllegalStateException("ADTS mal formé");
                        adtsBatches++;
                        if (units.size() > 1) groupedBatches++;
                    }
                }
                if (fix && units != null) {
                    for (GalleryExportPolicy.AdtsFrame unit : units) {
                        info.set(unit.getOffset(), unit.getSize(), pts + unit.getTimeOffsetUs(), flags);
                        out.writeSampleData(map.get(inputTrack), data, info);
                    }
                    outputAudioSamples += units.size();
                } else {
                    info.set(0, size, pts, flags);
                    out.writeSampleData(map.get(inputTrack), data, info);
                    if (inputTrack == audio) outputAudioSamples++;
                }
                in.advance();
            }
            out.stop();
            return result.put("ts", ts).put("markedAdts", markedAdts).put("audioBatches", audioBatches)
                    .put("adtsBatches", adtsBatches).put("groupedBatches", groupedBatches)
                    .put("writtenAacSamples", outputAudioSamples);
        } finally { out.release(); in.release(); }
    }

    private static JSONObject decode(String path) {
        JSONObject result = new JSONObject();
        MediaExtractor in = new MediaExtractor();
        MediaCodec decoder = null;
        try {
            in.setDataSource(path);
            MediaFormat input = null;
            for (int i = 0; i < in.getTrackCount(); i++) {
                MediaFormat format = in.getTrackFormat(i);
                if (format.getString(MediaFormat.KEY_MIME).startsWith("audio/")) { in.selectTrack(i); input = format; break; }
            }
            if (input == null) throw new IllegalStateException("Piste audio absente");
            decoder = MediaCodec.createDecoderByType(input.getString(MediaFormat.KEY_MIME));
            decoder.configure(input, null, null, 0);
            decoder.start();
            int channels = input.getInteger(MediaFormat.KEY_CHANNEL_COUNT), rate = input.getInteger(MediaFormat.KEY_SAMPLE_RATE);
            boolean inputEnded = false, outputEnded = false;
            int frames = 0;
            double sum = 0, sin = 0, cos = 0;
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            long deadline = SystemClock.elapsedRealtime() + 15000;
            while (!outputEnded && SystemClock.elapsedRealtime() < deadline) {
                if (!inputEnded) {
                    int slot = decoder.dequeueInputBuffer(2000);
                    if (slot >= 0) {
                        ByteBuffer data = decoder.getInputBuffer(slot); data.clear();
                        int size = in.readSampleData(data, 0);
                        if (size < 0) { decoder.queueInputBuffer(slot, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM); inputEnded = true; }
                        else { decoder.queueInputBuffer(slot, 0, size, in.getSampleTime(), 0); in.advance(); }
                    }
                }
                int slot = decoder.dequeueOutputBuffer(info, 2000);
                if (slot == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    MediaFormat format = decoder.getOutputFormat(); channels = format.getInteger(MediaFormat.KEY_CHANNEL_COUNT); rate = format.getInteger(MediaFormat.KEY_SAMPLE_RATE);
                    if (format.containsKey(MediaFormat.KEY_PCM_ENCODING) && format.getInteger(MediaFormat.KEY_PCM_ENCODING) != 2) throw new IllegalStateException("Décodage différent du PCM16 demandé");
                } else if (slot >= 0) {
                    ByteBuffer pcm = decoder.getOutputBuffer(slot).order(ByteOrder.LITTLE_ENDIAN);
                    for (int index = info.offset; index + channels * 2 <= info.offset + info.size; index += channels * 2) {
                        double value = pcm.getShort(index) / 32768.0;
                        double phase = 2 * Math.PI * 440.0 * frames / rate;
                        sin += value * Math.sin(phase); cos += value * Math.cos(phase); sum += value * value; frames++;
                    }
                    outputEnded = (info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0;
                    decoder.releaseOutputBuffer(slot, false);
                }
            }
            double energy = frames == 0 ? 0 : sum / frames;
            double power440 = frames == 0 ? 0 : 2 * (sin * sin + cos * cos) / ((double) frames * frames);
            result.put("frames", frames).put("eos", outputEnded).put("rms", Math.sqrt(energy))
                    .put("tone440PowerFraction", energy == 0 ? 0 : power440 / energy).put("sampleRate", rate).put("channels", channels);
        } catch (Exception e) { try { result.put("error", e.toString()); } catch (Exception ignored) {} }
        finally { if (decoder != null) { try { decoder.stop(); } catch (Exception ignored) {} decoder.release(); } in.release(); }
        return result;
    }

    public static void main(String[] args) throws Exception {
        if (Looper.getMainLooper() == null) Looper.prepareMainLooper();
        JSONObject report = new JSONObject();
        report.put("sourceDecoded", decode(args[0]));
        report.put("originalMux", remux(args[0], args[1], false));
        report.put("correctedMux", remux(args[0], args[2], true));
        report.put("originalDecoded", decode(args[1]));
        report.put("correctedDecoded", decode(args[2]));
        try (java.io.FileOutputStream file = new java.io.FileOutputStream(args[3])) {
            file.write(report.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8));
        }
    }
}
