package seven.motion.fixtureinput;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.inputmethodservice.InputMethodService;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import android.view.View;
import android.widget.TextView;

public final class FixtureInput extends InputMethodService {
    private static final String ACTION="seven.motion.fixtureinput.FIXTURE";
    private final BroadcastReceiver receiver=new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            EditorInfo editor=getCurrentInputEditorInfo();
            InputConnection input=getCurrentInputConnection();
            if (editor==null || input==null || !"com.manzilionellm.tvking.lab".equals(editor.packageName)) {
                setResultData("no-focused-LAB-input"); return;
            }
            String op=intent.getStringExtra("op");
            if ("hide".equals(op)) {
                requestHideSelf(0);
                setResultData("hidden-by-ime");
                return;
            }
            if ("next".equals(op)) {
                setResultData(input.performEditorAction(EditorInfo.IME_ACTION_NEXT)?"advanced":"next-rejected");
                return;
            }
            String value=intent.getStringExtra("value");
            if (!"commit".equals(op) || value==null || !value.matches("http://127[.]0[.]0[.]1:18773(/list[.]m3u[?]trial=m3u(5000|20000)r[0-9]+)?|(user|pass)xtream(5000|20000)r[0-9]+")) {
                setResultData("outside-local-fixture"); return;
            }
            input.beginBatchEdit();
            input.performContextMenuAction(android.R.id.selectAll);
            boolean accepted=input.commitText(value,1);
            input.endBatchEdit();
            setResultData(accepted?"fixture-committed":"commit-rejected");
        }
    };
    @Override public void onCreate() {
        super.onCreate(); registerReceiver(receiver,new IntentFilter(ACTION));
    }
    @Override public View onCreateInputView() {
        TextView label=new TextView(this);
        label.setText("7 MOTION · Saisie du catalogue de test");
        label.setPadding(24,20,24,20);
        return label;
    }
    @Override public void onDestroy() {
        unregisterReceiver(receiver); super.onDestroy();
    }
}
