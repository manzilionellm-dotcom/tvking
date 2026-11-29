package seven.motion.audit;

import android.graphics.Bitmap;
import android.graphics.Rect;
import android.os.Build;
import android.os.SystemClock;
import java.io.File;
import java.io.FileOutputStream;
import java.lang.reflect.Method;

/** Sonde de laboratoire du compositeur AOSP 7.1, lancée sur l'émulateur jetable. */
public final class LayerCapture {
    private static void capture(Method method, File output, int lo, int hi) throws Exception {
        Bitmap pixels = (Bitmap) method.invoke(null, new Rect(), 480, 720, lo, hi, false, 0);
        if (pixels == null) throw new IllegalStateException("no layer image");
        try (FileOutputStream stream = new FileOutputStream(output)) {
            if (!pixels.compress(Bitmap.CompressFormat.PNG, 100, stream)) {
                throw new IllegalStateException("PNG compression failed");
            }
        } finally { pixels.recycle(); }
    }

    public static void main(String[] args) throws Exception {
        if (Build.VERSION.SDK_INT != 25 || !"goldfish".equals(Build.HARDWARE) && !"ranchu".equals(Build.HARDWARE)) {
            throw new UnsupportedOperationException("API25 emulator only");
        }
        int video = Integer.parseInt(args[0]);
        int cover = Integer.parseInt(args[1]);
        int window = Integer.parseInt(args[2]);
        if (video <= 0 || cover < video || window < cover) throw new IllegalArgumentException("layer order");
        File dir = new File("/data/local/tmp/seven-motion-synthetic-layers");
        if (!dir.isDirectory() && !dir.mkdir()) throw new IllegalStateException("output unavailable");
        Method method = Class.forName("android.view.SurfaceControl").getMethod("screenshot", Rect.class,
                int.class, int.class, int.class, int.class, boolean.class, int.class);
        for (int i=0; i<3; i++) {
            capture(method, new File(dir, "video-"+i+".png"), video, video);
            capture(method, new File(dir, "through-cover-"+i+".png"), video, cover);
            capture(method, new File(dir, "cover-"+i+".png"), cover, cover);
            capture(method, new File(dir, "through-window-"+i+".png"), video, window);
            capture(method, new File(dir, "window-"+i+".png"), window, window);
            SystemClock.sleep(325);
        }
    }
}
