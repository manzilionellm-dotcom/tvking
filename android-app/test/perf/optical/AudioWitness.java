package test.optical.sound;

import android.app.Activity;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.os.Bundle;
import android.os.SystemClock;

/** Play only the fixture's 1100 Hz control tone on the disposable emulator. */
public class AudioWitness extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        new Thread(() -> {
            int rate = 48000;
            short[] tone = new short[3 * rate];
            for (int i = 0; i < tone.length; i++) {
                tone[i] = (short)(8000 * Math.sin(2 * Math.PI * 1100 * i / rate));
            }
            AudioTrack track = new AudioTrack.Builder()
                .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build())
                .setAudioFormat(new AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).setSampleRate(rate).build())
                .setTransferMode(AudioTrack.MODE_STATIC).setBufferSizeInBytes(2 * tone.length).build();
            track.write(tone, 0, tone.length);
            track.play();
            SystemClock.sleep(3300);
            track.release();
            runOnUiThread(this::finish);
        }).start();
    }
}
