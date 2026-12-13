import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import java.util.Locale;
public class FormatProbe {
  public static void main(String[] args) {
    for (MediaCodecInfo codec : new MediaCodecList(MediaCodecList.REGULAR_CODECS).getCodecInfos()) {
      if (codec.isEncoder()) continue;
      for (String mime : codec.getSupportedTypes()) {
        if (!mime.equals("video/avc") && !mime.equals("video/hevc") && !mime.equals("video/av01")) continue;
        try {
          MediaCodecInfo.VideoCapabilities video = codec.getCapabilitiesForType(mime).getVideoCapabilities();
          if (video == null) continue;
          for (int[] shape : new int[][]{{1280,720,25},{1920,1080,30},{3840,2160,25},{7680,4320,25}}) {
            System.out.printf(Locale.US,"%s %d %d %d %s %s%n", mime, shape[0], shape[1], shape[2],
               video.areSizeAndRateSupported(shape[0],shape[1],shape[2]), codec.isHardwareAccelerated());
          }
        } catch (Exception ignored) {}
      }
    }
  }
}
