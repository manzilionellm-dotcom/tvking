package seven.motion.labcontact;

import android.app.Activity;
import android.os.Bundle;
import android.widget.TextView;
import android.content.ClipData;
import android.content.ClipboardManager;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;

public final class Compare extends Activity {
  private TextView status;
  private boolean finished;

  @Override public void onCreate(Bundle state) {
    super.onCreate(state);
    status=new TextView(this);
    status.setText("PREPARATION");
    setContentView(status);
  }
  @Override public void onWindowFocusChanged(boolean focus) {
    super.onWindowFocusChanged(focus);
    if (!focus || finished) return;
    finished=true;
    status.postDelayed(()->{
      ClipboardManager clipboard=getSystemService(ClipboardManager.class);
      if ("reset".equals(getIntent().getStringExtra("mode"))) {
        clipboard.setPrimaryClip(ClipData.newPlainText("test","seven-motion-fixture-empty"));
        status.setText("FIXTURE-READY");
        return;
      }
      ClipData clip=clipboard.getPrimaryClip();
      String verdict="CLIPBOARD-EMPTY";
      if (clip!=null && clip.getItemCount()==1 && clip.getItemAt(0).getText()!=null) {
        try {
          byte[] digest=MessageDigest.getInstance("SHA-256").digest(clip.getItemAt(0).getText().toString().getBytes(StandardCharsets.UTF_8));
          StringBuilder hex=new StringBuilder();
          for (byte b:digest) hex.append(String.format(java.util.Locale.ROOT,"%02x",b&255));
          verdict=hex.toString().equals(getIntent().getStringExtra("expected"))?"EXACT-MATCH":"DIFFERENT";
        } catch (Exception e) {verdict="CHECK-UNAVAILABLE";}
      }
      status.setText(verdict);
      clipboard.setPrimaryClip(ClipData.newPlainText("test","seven-motion-fixture-empty"));
    },350);
  }
}
