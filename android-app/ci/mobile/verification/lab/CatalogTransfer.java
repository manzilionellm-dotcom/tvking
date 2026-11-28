package seven.motion.qa;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Measures the local Android network leg of the two controlled import routes. */
public final class CatalogTransfer {
    private static final Pattern TRIAL = Pattern.compile("[?&](?:trial=|username=user)((?:m3u|xtream)(?:5000|20000)r[01])(?:&|$)");
    private static int sourcePort = 18774;

    private static void forward(Socket client) throws IOException {
        client.setSoTimeout(12000);
        BufferedReader reader = new BufferedReader(new InputStreamReader(client.getInputStream(), StandardCharsets.US_ASCII));
        String request = reader.readLine();
        if (request == null || request.length() > 2048) return;
        String[] parts = request.split(" ");
        if (parts.length != 3 || !parts[0].equals("GET")) return;
        String path = parts[1];
        boolean playlist = path.startsWith("/list.m3u?");
        if (!playlist && !path.startsWith("/player_api.php?")) return;
        for (int lines = 0; lines < 64; lines++) {
            String header = reader.readLine();
            if (header == null || header.length() > 8192) return;
            if (header.isEmpty()) break;
        }
        Matcher trial = TRIAL.matcher(path);
        String id = trial.find() ? trial.group(1) : "";
        boolean catalogue = playlist || path.contains("action=get_live_streams");
        long start = System.nanoTime();
        HttpURLConnection source = (HttpURLConnection)new URL("http://127.0.0.1:" + sourcePort + path).openConnection();
        source.setInstanceFollowRedirects(false);
        source.setConnectTimeout(10000);
        source.setReadTimeout(35000);
        source.setRequestProperty("Accept-Encoding", "identity");
        try {
            int code = source.getResponseCode();
            long headers = System.nanoTime();
            int expected = source.getContentLength();
            if (expected < 0 || expected > 10 * 1024 * 1024) return;
            OutputStream output = client.getOutputStream();
            String type = playlist ? "application/vnd.apple.mpegurl" : "application/json";
            String response = "HTTP/1.1 " + code + " " + (code == 200 ? "OK" : "Error")
                + "\r\nContent-Type: " + type + "\r\nContent-Length: " + expected + "\r\nConnection: close\r\n\r\n";
            output.write(response.getBytes(StandardCharsets.US_ASCII));
            long first = 0, last = 0, copied = 0;
            byte[] bytes = new byte[32768];
            try (InputStream input = code >= 400 ? source.getErrorStream() : source.getInputStream()) {
                int read;
                while (input != null && (read = input.read(bytes)) >= 0) {
                    if (read == 0) continue;
                    last = System.nanoTime();
                    if (first == 0) first = last;
                    output.write(bytes, 0, read);
                    copied += read;
                }
                output.flush();
            }
            long delivery = System.nanoTime();
            if (catalogue && !id.isEmpty() && code == 200 && copied == expected && first > 0) {
                System.out.println("{\"trial\":\"" + id + "\",\"bytes\":" + copied
                    + ",\"http_headers_us\":" + (headers-start)/1000 + ",\"download_us\":" + (last-start)/1000
                    + ",\"body_us\":" + (last-first)/1000 + ",\"forwarded_us\":" + (delivery-start)/1000 + "}");
            }
        } finally { source.disconnect(); }
    }
    public static void main(String[] args) throws IOException {
        int port = args.length == 2 ? Integer.parseInt(args[0]) : 18773;
        if (args.length == 2) sourcePort = Integer.parseInt(args[1]);
        try (ServerSocket server = new ServerSocket(port, 16, InetAddress.getByName("127.0.0.1"))) {
            System.out.println("{\"ready\":true}");
            while (true) {
                Socket next = server.accept();
                new Thread(() -> {
                    try (Socket client = next) { forward(client); }
                    catch (IOException ignored) { /* A cancelled request emits no success metric. */ }
                }).start();
            }
        }
    }
}
