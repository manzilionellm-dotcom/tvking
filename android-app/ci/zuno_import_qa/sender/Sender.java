package test.zuno.sender;

import android.app.Activity;
import android.content.*;
import android.net.Uri;
import android.util.Log;

public class Sender extends Activity {
    boolean sent;

    @Override protected void onStop() {
        super.onStop();
        if (sent) finish();
    }
    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (!focused || sent) return;
        sent = true;
        String pkg = "com.sevenmotion.tv.seven_tv.lab.direct";
        if (getIntent().hasExtra("m3u")) {
            ClipboardManager cb = (ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
            String value = getIntent().getStringExtra("m3u");
            cb.setPrimaryClip(ClipData.newPlainText("Playlist QA", value));
            ClipData readback = cb.getPrimaryClip();
            if (readback == null || !value.contentEquals(readback.getItemAt(0).getText())) {
                throw new IllegalStateException("La copie dans le presse-papiers a échoué");
            }
            String nonce = getIntent().getStringExtra("sample");
            Log.i("ZunoQaSender", "copied " + nonce);
            // Rester réellement au premier plan. Le banc quitte ensuite cet écran
            // par Home, puis lance le vrai raccourci de ZUNO depuis le lanceur.
            return;
        } else {
            Uri stream = Uri.parse("content://test.zuno.source/shared/video");
            Intent share = new Intent(Intent.ACTION_SEND);
            share.setType("video/mp4");
            share.setPackage(pkg);
            share.putExtra(Intent.EXTRA_STREAM, stream);
            share.setClipData(ClipData.newRawUri("video", stream));
            share.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            startActivity(share);
        }
        finish();
    }
}
