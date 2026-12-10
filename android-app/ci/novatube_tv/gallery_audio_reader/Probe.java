package test.qa.galleryaudio;

import android.app.Activity;
import android.media.AudioFormat;
import android.media.MediaCodec;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.os.Bundle;
import android.os.SystemClock;
import java.io.File;
import java.io.FileOutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import org.json.JSONObject;

/** Client distinct de NOVATUBE. Vérifie le signal PCM réel décodé depuis l'URI publique. */
public class Probe extends Activity {
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        new Thread(() -> {
            JSONObject result = new JSONObject();
            int hz = getIntent().getIntExtra("frequency", 440);
            try {
                inspect(result, hz);
            } catch (Exception e) {
                try { result.put("status","incomplete"); result.put("error",e.toString()); } catch (Exception ignored) {}
            }
            File tmp = new File(getFilesDir(),"result.tmp");
            try (FileOutputStream stream = new FileOutputStream(tmp)) {
                stream.write(result.toString().getBytes("UTF-8"));
            } catch (Exception e) { throw new RuntimeException(e); }
            if (!tmp.renameTo(new File(getFilesDir(),"result.json"))) throw new IllegalStateException("rename");
            runOnUiThread(this::finish);
        }).start();
    }

    private void inspect(JSONObject report, int hz) throws Exception {
        MediaExtractor demux = new MediaExtractor();
        MediaCodec codec = null;
        try {
            demux.setDataSource(this,getIntent().getData(),null);
            MediaFormat track = null;
            for (int i=0; i<demux.getTrackCount(); i++) {
                MediaFormat current = demux.getTrackFormat(i);
                if (current.getString(MediaFormat.KEY_MIME).startsWith("audio/")) {
                    demux.selectTrack(i);
                    track=current;
                    break;
                }
            }
            if (track==null) throw new IllegalStateException("MediaExtractor: aucune piste audio");
            String mime=track.getString(MediaFormat.KEY_MIME);
            report.put("mime",mime);
            codec=MediaCodec.createDecoderByType(mime);
            report.put("decoder",codec.getName());
            codec.configure(track,null,null,0);
            codec.start();
            int channels=track.getInteger(MediaFormat.KEY_CHANNEL_COUNT);
            int sampleRate=track.getInteger(MediaFormat.KEY_SAMPLE_RATE);
            int encoding=AudioFormat.ENCODING_PCM_16BIT;
            long start=SystemClock.elapsedRealtime();
            long deadline=start+22000;
            int queuedInputs=0, outputBuffers=0;
            int queuedBytes=0;
            boolean outputEos=false;
            boolean eos=false;
            int samples=0, windowN=0, windows=0;
            double power=0,target=0,other=0,real=0,imag=0,real2=0,imag2=0;
            int otherHz=hz==440?660:440;
            MediaCodec.BufferInfo info=new MediaCodec.BufferInfo();
            while (SystemClock.elapsedRealtime()<deadline && samples<sampleRate*4) {
                if (!eos) {
                    int i=codec.dequeueInputBuffer(5000);
                    if (i>=0) {
                        ByteBuffer b=codec.getInputBuffer(i); b.clear();
                        int count=demux.readSampleData(b,0);
                        if (count<0) {
                            codec.queueInputBuffer(i,0,0,0,MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                            eos=true;
                        } else {
                            codec.queueInputBuffer(i,0,count,demux.getSampleTime(),0);
                            queuedInputs++; queuedBytes+=count;
                            demux.advance();
                        }
                    }
                }
                int i=codec.dequeueOutputBuffer(info,5000);
                if (i==MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    MediaFormat out=codec.getOutputFormat();
                    channels=out.getInteger(MediaFormat.KEY_CHANNEL_COUNT);
                    sampleRate=out.getInteger(MediaFormat.KEY_SAMPLE_RATE);
                    if (out.containsKey(MediaFormat.KEY_PCM_ENCODING)) encoding=out.getInteger(MediaFormat.KEY_PCM_ENCODING);
                } else if (i>=0) {
                    if (encoding!=AudioFormat.ENCODING_PCM_16BIT && encoding!=AudioFormat.ENCODING_PCM_FLOAT)
                        throw new IllegalStateException("Format PCM non pris en charge: "+encoding);
                    outputBuffers++;
                    if (info.size>0) {
                        ByteBuffer buf=codec.getOutputBuffer(i).duplicate().order(ByteOrder.nativeOrder());
                        buf.position(info.offset); buf.limit(info.offset+info.size);
                        int bytes=encoding==AudioFormat.ENCODING_PCM_FLOAT?4:2;
                        while (buf.remaining()>=channels*bytes) {
                            double value=encoding==AudioFormat.ENCODING_PCM_FLOAT?buf.getFloat():buf.getShort()/32768.0;
                            buf.position(buf.position()+(channels-1)*bytes);
                            double phase=2*Math.PI*windowN/sampleRate;
                            real+=value*Math.cos(phase*hz); imag+=value*Math.sin(phase*hz);
                            real2+=value*Math.cos(phase*otherHz); imag2+=value*Math.sin(phase*otherHz);
                            power+=value*value; samples++; windowN++;
                            if (windowN>=sampleRate/10) {
                                target+=Math.hypot(real,imag)/windowN;
                                other+=Math.hypot(real2,imag2)/windowN;
                                windows++; windowN=0; real=imag=real2=imag2=0;
                            }
                        }
                    }
                    codec.releaseOutputBuffer(i,false);
                    if ((info.flags&MediaCodec.BUFFER_FLAG_END_OF_STREAM)!=0) { outputEos=true; break; }
                }
            }
            report.put("queued_input_samples",queuedInputs); report.put("queued_input_bytes",queuedBytes);
            report.put("output_buffers",outputBuffers); report.put("output_eos",outputEos);
            report.put("decode_elapsed_ms",SystemClock.elapsedRealtime()-start);
            report.put("deadline_elapsed",SystemClock.elapsedRealtime()>=deadline);
            double rms=samples==0?0:Math.sqrt(power/samples);
            target=windows>0?target/windows:0;
            other=windows>0?other/windows:0;
            report.put("samples_per_channel",samples); report.put("sample_rate",sampleRate);
            report.put("rms",rms); report.put("frequency_hz",hz);
            report.put("target_amplitude",target); report.put("other_amplitude",other);
            report.put("status",samples>=sampleRate&&rms>.002&&target>.001&&target>3*other?"passed":"incomplete");
        } finally {
            if (codec!=null) codec.release();
            demux.release();
        }
    }
}
