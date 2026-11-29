package seven.motion.labcontact;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.os.Bundle;
import android.os.SystemClock;
import android.text.InputType;
import android.view.View;
import android.view.WindowManager;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.nio.charset.StandardCharsets;
import java.io.FileOutputStream;
import java.security.MessageDigest;

public final class Compare extends Activity {
    private static final String SENTINEL = "seven-motion-fixture-empty";
    private TextView status;
    private EditText input;
    private boolean initialized;
    private boolean resetWritten;
    private long deadline;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        status = new TextView(this);
        status.setText("PREPARATION");
        input = new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        input.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        input.setSaveEnabled(false);
        input.setShowSoftInputOnFocus(false);
        layout.addView(status); layout.addView(input); setContentView(layout);
        input.requestFocus();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (!focused || initialized) return;
        initialized = true;
        deadline = SystemClock.elapsedRealtime()+6500;
        status.postDelayed(this::sample, 250);
    }

    private void publish(String value) {
        status.setText(value);
        String operation=getIntent().getStringExtra("operation");
        if (operation==null || !operation.matches("[a-f0-9]{24}")) return;
        try (FileOutputStream file=openFileOutput("receipt-"+operation,MODE_PRIVATE)) {
            file.write(value.getBytes(StandardCharsets.US_ASCII));
            file.flush();
        } catch (Exception ignored) {}
    }

    private void again() { status.postDelayed(this::sample, 180); }

    private void sample() {
        if (!hasWindowFocus()) {
            if (SystemClock.elapsedRealtime() < deadline) again();
            else publish("CHECK-UNAVAILABLE");
            return;
        }
        ClipboardManager clipboard = getSystemService(ClipboardManager.class);
        String mode = getIntent().getStringExtra("mode");
        if ("reset".equals(mode)) {
            if (!resetWritten) {
                resetWritten=true;
                clipboard.setPrimaryClip(ClipData.newPlainText("fixture",SENTINEL));
                again(); return;
            }
            try {
                ClipData c=clipboard.getPrimaryClip();
                CharSequence value=c!=null && c.getItemCount()==1 ? c.getItemAt(0).getText() : null;
                if (value!=null && SENTINEL.contentEquals(value)) { publish("FIXTURE-READY"); return; }
            } catch(Exception ignored) {}
            if (SystemClock.elapsedRealtime()<deadline) again(); else publish("CHECK-UNAVAILABLE");
            return;
        }
        String verdict = null;
        try {
            // Exercise standard Android paste into a focused, masked, non-persistent input.
            // No plaintext is delivered to instrumentation, screenshots or Android accessibility.
            input.onTextContextMenuItem(android.R.id.paste);
            String value=input.getText().toString();
            input.getText().clear();
            if (!value.isEmpty()) {
                byte[] digest=MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
                StringBuilder hex=new StringBuilder();
                for (byte b:digest) hex.append(String.format(java.util.Locale.ROOT,"%02x",b&255));
                if (hex.toString().equals(getIntent().getStringExtra("expected"))) verdict="EXACT-MATCH";
                else if (SENTINEL.equals(value)) verdict="SENTINEL-UNCHANGED";
                else if (value.matches("(?i)MK(:[0-9A-F]{2}){5}")) verdict="OTHER-VALID-CODE";
                else verdict="OTHER-FORMAT";
            }
        } catch(Exception ignored) {}
        if (verdict==null && SystemClock.elapsedRealtime()<deadline) { again(); return; }
        if (verdict==null) verdict="CLIPBOARD-EMPTY";
        publish(verdict);
        if (!"calibration".equals(mode)) clipboard.setPrimaryClip(ClipData.newPlainText("fixture",SENTINEL));
    }
}
