package test.zuno.sender;

import android.content.*;
import android.content.res.AssetFileDescriptor;
import android.database.*;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.*;

public class ClipProvider extends ContentProvider {
    private static final String NAME = "Zuno-qa-recu.mp4";
    private File file() { return new File(getContext().getCacheDir(), NAME); }
    public boolean onCreate() {
        try (InputStream in = getContext().getAssets().open(NAME); OutputStream out = new FileOutputStream(file())) {
            byte[] buf = new byte[8192]; int n;
            while ((n = in.read(buf)) >= 0) out.write(buf, 0, n);
            return true;
        } catch (IOException e) { throw new IllegalStateException(e); }
    }
    public String getType(Uri uri) { return "video/mp4"; }
    public Cursor query(Uri uri, String[] p, String s, String[] a, String order) {
        if (p == null) p = new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
        MatrixCursor c = new MatrixCursor(p);
        MatrixCursor.RowBuilder row = c.newRow();
        for (String col : p) row.add(OpenableColumns.DISPLAY_NAME.equals(col) ? NAME : OpenableColumns.SIZE.equals(col) ? file().length() : null);
        return c;
    }
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (!"r".equals(mode)) throw new FileNotFoundException();
        return ParcelFileDescriptor.open(file(), ParcelFileDescriptor.MODE_READ_ONLY);
    }
    public Uri insert(Uri u, ContentValues v) { throw new UnsupportedOperationException(); }
    public int delete(Uri u,String s,String[] a) { throw new UnsupportedOperationException(); }
    public int update(Uri u,ContentValues v,String s,String[] a) { throw new UnsupportedOperationException(); }
}
