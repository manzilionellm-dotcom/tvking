package seven.motion.audit;

import android.app.Activity;
import android.graphics.Bitmap;
import android.media.MediaPlayer;
import android.os.Bundle;
import android.os.Handler;
import android.os.SystemClock;
import android.util.Log;
import android.view.PixelCopy;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;

/** Témoin Android indépendant. Cette activité de test ne charge que les deux chaînes locales. */
public final class SurfaceControlActivity extends Activity implements SurfaceHolder.Callback {
    private final Handler main = new Handler();
    private MediaPlayer player;
    private SurfaceView display;
    private String channel;
    private int sample;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        channel = "B".equals(getIntent().getStringExtra("channel")) ? "B" : "A";
        display = new SurfaceView(this);
        display.getHolder().addCallback(this);
        setContentView(display);
    }

    @Override public void surfaceCreated(SurfaceHolder holder) {
        try {
            player = new MediaPlayer();
            player.setDisplay(holder);
            player.setOnErrorListener((mp, what, extra) -> {
                Log.i("SevenNativeRef", "error=" + what + "," + extra);
                return true;
            });
            player.setOnInfoListener((mp, what, extra) -> {
                Log.i("SevenNativeRef", "info=" + what + "," + extra);
                return false;
            });
            player.setOnPreparedListener(mp -> {
                Log.i("SevenNativeRef", "prepared " + mp.getVideoWidth() + "x" + mp.getVideoHeight());
                mp.start();
                main.postDelayed(this::copySurface, 500);
            });
            String entry = channel.equals("A") ? "0" : "1";
            player.setDataSource("http://127.0.0.1:18749/" + channel + "/live.m3u8?entry=" + entry);
            player.prepareAsync();
        } catch (IOException | RuntimeException e) {
            Log.i("SevenNativeRef", "setup_error=" + e.getClass().getSimpleName());
        }
    }

    private void copySurface() {
        if (player == null || !display.getHolder().getSurface().isValid() || sample >= 18) return;
        final int number = sample++;
        final Bitmap pixels = Bitmap.createBitmap(480, 320, Bitmap.Config.ARGB_8888);
        PixelCopy.request(display, pixels, result -> {
            if (result == PixelCopy.SUCCESS) {
                File image = new File(getFilesDir(), "ref-" + channel + "-" + number + ".png");
                try (FileOutputStream output = new FileOutputStream(image)) {
                    pixels.compress(Bitmap.CompressFormat.PNG, 100, output);
                } catch (IOException e) { Log.i("SevenNativeRef", "save_error"); }
            }
            Log.i("SevenNativeRef", "copy=" + result + " sample=" + number + " bootMs=" + SystemClock.elapsedRealtime());
            pixels.recycle();
            if (player != null) main.postDelayed(this::copySurface, 700);
        }, main);
    }

    @Override public void surfaceChanged(SurfaceHolder holder, int format, int w, int h) {}
    @Override public void surfaceDestroyed(SurfaceHolder holder) {
        main.removeCallbacksAndMessages(null);
        if (player != null) { player.release(); player = null; }
    }
}
