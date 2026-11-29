package test.zuno.sender;

import android.app.Activity;
import android.content.*;
import android.net.Uri;

public class Sender extends Activity {
    boolean sent;
    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (!focused || sent) return;
        sent = true;
        String pkg = "com.sevenmotion.tv.seven_tv.lab.imports";
        if (getIntent().hasExtra("m3u")) {
            ClipboardManager cb = (ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
            cb.setPrimaryClip(ClipData.newPlainText("Playlist QA", getIntent().getStringExtra("m3u")));
            Intent open = new Intent(Intent.ACTION_MAIN);
            open.setComponent(new ComponentName(pkg, "com.example.tv_king.MainActivity"));
            startActivity(open);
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
