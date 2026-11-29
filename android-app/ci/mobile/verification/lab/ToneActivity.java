package seven.motion.labtone;
import android.app.Activity;
import android.os.Bundle;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioTrack;

public final class ToneActivity extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        new Thread(() -> {
            final int rate = 16000;
            short[] sequence = new short[rate * 5];
            for (int i = 0; i < sequence.length; i++) {
                double second = (double)i/rate;
                int tone = second>=.35 && second<2 ? 440 : second>=2.5 && second<4.4 ? 880 : 0;
                sequence[i] = (short)(10000*Math.sin(2*Math.PI*tone*second));
            }
            AudioTrack output = new AudioTrack(AudioManager.STREAM_MUSIC,rate,AudioFormat.CHANNEL_OUT_MONO,
                AudioFormat.ENCODING_PCM_16BIT,sequence.length*2,AudioTrack.MODE_STATIC);
            try {
                output.write(sequence,0,sequence.length);
                output.play();
                android.os.SystemClock.sleep(5050);
                output.stop();
            } finally {
                output.release();
                runOnUiThread(this::finish);
            }
        },"seven-lab-tone").start();
    }
}
