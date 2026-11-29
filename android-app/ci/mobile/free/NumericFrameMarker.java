package com.manzilionellm.novatube_video;

/** Reads only the two fiducials, channel colour and eight bits of the synthetic CI video. */
public final class NumericFrameMarker {
    private static int red(int pixel) { return (pixel >>> 16) & 255; }
    private static int green(int pixel) { return (pixel >>> 8) & 255; }
    private static int blue(int pixel) { return pixel & 255; }

    public static int read(int[] pixels, int width, int height) {
        int[] hits = new int[width];
        for (int y = height / 12; y < 11 * height / 12; y += 2) {
            int count = 0;
            int line = y * width;
            for (int x = width / 10; x < 9 * width / 10; x++) {
                int p = pixels[line + x];
                if (green(p) > 155 && Math.max(red(p), blue(p)) < 100) hits[count++] = x;
            }
            if (count == 0) continue;
            int left = hits[count / 2];
            count = 0;
            for (int x = left + 9; x < 9 * width / 10; x++) {
                int p = pixels[line + x];
                if (Math.min(red(p), green(p)) > 155 && blue(p) < 100) hits[count++] = x;
            }
            if (count == 0) continue;
            int span = hits[count / 2] - left;
            if (span < 16) continue;
            int colour = pixels[line + Math.max(0, left - Math.max(4, span / 10))];
            int channelBits;
            if (red(colour) > 145 && red(colour) > 2 * Math.max(blue(colour), green(colour))) channelBits = 0;
            else if (blue(colour) > 145 && blue(colour) > 2 * Math.max(red(colour), green(colour))) channelBits = 256;
            else continue;
            int marker = channelBits;
            boolean valid = true;
            for (int i = 0; i < 8; i++) {
                int x = Math.min(width - 1, (int)Math.rint(left + span * (8 + 8 * i) / 68.0));
                int p = pixels[line + x];
                int high = Math.max(red(p), Math.max(blue(p), green(p)));
                int low = Math.min(red(p), Math.min(blue(p), green(p)));
                if (high - low > 55 || (75 < high && high < 180)) { valid = false; break; }
                if (low > 145) marker |= 1 << i;
            }
            if (valid) return marker;
        }
        return -1;
    }
    public static int darkPermille(int[] pixels, int width, int height) {
        int dark=0, count=0;
        for (int y=height/3; y<2*height/3; y++) {
            for (int x=width/4; x<3*width/4; x++) {
                int pixel=pixels[y*width+x];
                if (Math.max(red(pixel),Math.max(green(pixel),blue(pixel))) < 16) dark++;
                count++;
            }
        }
        return count==0 ? -1 : (int)(1000L*dark/count);
    }
    private NumericFrameMarker() {}
}
