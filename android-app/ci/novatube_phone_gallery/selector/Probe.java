package test.qa.gallerypick;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.provider.MediaStore;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import org.json.JSONObject;

/** Demande une vidéo à la grille Android. Ne demande aucun accès global aux médias. */
public class Probe extends Activity {
    private static final int PICK_VIDEO = 20;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        if (state == null) {
            Intent picker = new Intent(MediaStore.ACTION_PICK_IMAGES);
            picker.setType("video/mp4");
            startActivityForResult(picker, PICK_VIDEO);
        }
    }

    @Override public void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != PICK_VIDEO) return;
        new Thread(() -> {
            JSONObject evidence = new JSONObject();
            try {
                if (resultCode != RESULT_OK || data == null || data.getData() == null) {
                    throw new IllegalStateException("Aucune vidéo sélectionnée par la galerie système");
                }
                Uri selected = data.getData();
                MessageDigest hash = MessageDigest.getInstance("SHA-256");
                long bytes = 0;
                try (InputStream stream = getContentResolver().openInputStream(selected)) {
                    byte[] buffer = new byte[65536];
                    int length;
                    while ((length = stream.read(buffer)) != -1) {
                        bytes += length;
                        hash.update(buffer, 0, length);
                    }
                }
                StringBuilder hex = new StringBuilder();
                for (byte b : hash.digest()) hex.append(String.format("%02x", b & 255));
                evidence.put("picker_uri", selected.toString());
                evidence.put("mime", getContentResolver().getType(selected));
                evidence.put("bytes", bytes);
                evidence.put("sha256", hex.toString());
                // C'est cette URI accordée par la galerie qui est ensuite décodée.
                // Le lecteur indépendant n'a aucune permission de médiathèque.
                Intent reader = new Intent(Intent.ACTION_VIEW);
                reader.setClassName("test.qa.galleryaudio", "test.qa.galleryaudio.Probe");
                reader.setDataAndType(selected, "video/mp4");
                reader.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                reader.putExtra("frequency", 440);
                startActivity(reader);
                evidence.put("status", "passed");
            } catch (Exception problem) {
                try { evidence.put("error", problem.toString()); } catch (Exception ignored) {}
            }
            File tmp = new File(getFilesDir(), "selection.tmp");
            try (FileOutputStream stream = new FileOutputStream(tmp)) {
                stream.write(evidence.toString().getBytes(StandardCharsets.UTF_8));
            } catch (Exception e) { throw new RuntimeException(e); }
            if (!tmp.renameTo(new File(getFilesDir(), "selection.json"))) {
                throw new IllegalStateException("Écriture incomplète du résultat");
            }
            runOnUiThread(this::finish);
        }).start();
    }
}
