package qa.seven.delivery;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;
import java.util.Locale;

/** Runs in the disposable Android guest. The runner transfers only this tool with adb. */
public final class ReceiveApk {
    public static void main(String[] args) throws Exception {
        if (args.length != 4) throw new IllegalArgumentException("Expected URL, file, size, hash");
        URL url = new URL(args[0]);
        if (!url.getHost().equals("127.0.0.1") || !url.getProtocol().equals("http")) {
            throw new IllegalArgumentException("Loopback transport required");
        }
        long expectedBytes = Long.parseLong(args[2]);
        File destination = new File(args[1]);
        File partial = new File(destination.getAbsolutePath() + ".part");
        if (partial.exists() || destination.exists()) throw new IllegalStateException("Fresh destination required");
        HttpURLConnection conn = (HttpURLConnection) url.openConnection();
        conn.setConnectTimeout(12000);
        conn.setReadTimeout(30000);
        conn.setInstanceFollowRedirects(false);
        conn.setRequestProperty("Accept-Encoding","identity");
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        long count = 0;
        try {
            if (conn.getResponseCode()!=200 || conn.getContentLengthLong()!=expectedBytes)
                throw new IllegalStateException("Incomplete HTTP response");
            try (InputStream input = conn.getInputStream(); FileOutputStream out = new FileOutputStream(partial)) {
                byte[] buffer = new byte[131072];
                int n;
                while ((n=input.read(buffer))!=-1) {
                    count += n;
                    if (count>expectedBytes) throw new IllegalStateException("Excess bytes in response");
                    out.write(buffer,0,n);
                    digest.update(buffer,0,n);
                }
                out.getFD().sync();
            }
            StringBuilder hex = new StringBuilder();
            for (byte b:digest.digest()) hex.append(String.format(Locale.ROOT,"%02x",b & 255));
            if (count!=expectedBytes || !hex.toString().equals(args[3]))
                throw new IllegalStateException("Received candidate identity mismatch");
            if (!partial.renameTo(destination)) throw new IllegalStateException("Cannot finalize received candidate");
            System.out.println("{\"http_status\":200,\"bytes\":"+count+",\"guest_receive_sha256\":\""+hex+"\"}");
        } finally {
            conn.disconnect();
            if (partial.exists()) partial.delete();
        }
    }
}
