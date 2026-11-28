package seven.motion.vpnlab;

import android.app.Activity;
import android.content.Intent;
import android.net.VpnService;
import android.os.Bundle;

public final class Consent extends Activity {
    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        String mode=getIntent().getStringExtra("mode");
        if ("off".equals(mode)) {
            stopService(new Intent(this,Tunnel.class));
            finish();
            return;
        }
        if (!"allow".equals(mode) && !"isolate".equals(mode)) {
            finish();
            return;
        }
        Intent request=VpnService.prepare(this);
        if (request!=null) startActivityForResult(request,7);
        else startTunnel();
    }
    @Override protected void onActivityResult(int request, int status, Intent data) {
        super.onActivityResult(request,status,data);
        if (request==7 && status==RESULT_OK) startTunnel();
        else finish();
    }
    private void startTunnel() {
        Intent start=new Intent(this,Tunnel.class);
        start.putExtra("mode",getIntent().getStringExtra("mode"));
        startForegroundService(start);
        finish();
    }
}
