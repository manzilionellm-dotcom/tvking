package seven.motion.vpnlab;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.Intent;
import android.net.VpnService;
import android.os.ParcelFileDescriptor;
import android.util.Log;
import java.io.FileInputStream;
import java.io.IOException;

public final class Tunnel extends VpnService {
    static final String SESSION="7MOTION-LAB-QA";
    private ParcelFileDescriptor tun;
    @Override public int onStartCommand(Intent intent,int flags,int startId) {
        NotificationManager mgr=getSystemService(NotificationManager.class);
        mgr.createNotificationChannel(new NotificationChannel("vpn","LAB VPN",NotificationManager.IMPORTANCE_LOW));
        startForeground(7,new Notification.Builder(this,"vpn").setSmallIcon(android.R.drawable.ic_secure)
            .setContentTitle("7 MOTION local routing test").build());
        closeTunnel();
        String mode=intent==null?null:intent.getStringExtra("mode");
        if (!"allow".equals(mode) && !"isolate".equals(mode)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        try {
            Builder b=new Builder().setSession(SESSION+"-"+mode).setMtu(1500)
                .setBlocking(true).addAddress("198.18.77.2",32).addRoute("198.18.77.1",32)
                .addAllowedApplication("com.manzilionellm.tvking.lab");
            // 10.0.2.2 is the Android Emulator's documented alias for the host loopback.
            if ("isolate".equals(mode)) b.addRoute("10.0.2.2",32);
            tun=b.establish();
            if (tun==null) throw new IOException("VPN consent lost");
            final ParcelFileDescriptor reader=tun;
            new Thread(() -> discardFixtureOnly(reader), "lab-vpn-packets").start();
            Log.i("SevenLabVpn","ESTABLISHED "+mode);
        } catch (Exception e) {
            Log.e("SevenLabVpn","ESTABLISH_FAILED "+e.getClass().getSimpleName());
            stopSelf();
        }
        return START_NOT_STICKY;
    }
    private void discardFixtureOnly(ParcelFileDescriptor dup) {
        // No output socket or upstream VPN server exists. No payload or source address is retained.
        try (FileInputStream in=new ParcelFileDescriptor.AutoCloseInputStream(dup)) {
            byte[] packet=new byte[1600];
            int size, observed=0;
            while ((size=in.read(packet))>=0) {
                if (size<40 || (packet[0]>>>4)!=4 || packet[9]!=6) continue;
                int header=(packet[0]&15)*4;
                if (header<20 || header+4>size) continue;
                int destPort=((packet[header+2]&255)<<8)|(packet[header+3]&255);
                if (packet[16]==10 && packet[17]==0 && packet[18]==2 && packet[19]==2 && destPort==18751) {
                    if (++observed<=8) Log.i("SevenLabVpn","DROPPED_FIXTURE_DESCRIPTOR "+observed);
                }
            }
        } catch (IOException stopped) { /* discarded when stopping the test service */ }
    }
    private void closeTunnel() {
        if (tun!=null) {
            try { tun.close(); } catch (IOException closed) { }
            tun=null;
        }
    }
    @Override public void onDestroy() {
        closeTunnel();
        Log.i("SevenLabVpn","CLOSED");
        super.onDestroy();
    }
}
