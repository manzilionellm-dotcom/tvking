package seven.lab;
import android.os.Looper;
import android.os.SystemClock;
import dalvik.system.PathClassLoader;
import java.lang.reflect.Method;
public final class Converter {
  public static void main(String[] args) {
    try {
      Looper.prepareMainLooper();
      PathClassLoader loader=new PathClassLoader(args[0], args[1], ClassLoader.getSystemClassLoader());
      Class<?> ff=Class.forName("com.antonkarpenko.ffmpegkit.FFmpegKit",true,loader);
      Class<?> session=Class.forName("com.antonkarpenko.ffmpegkit.AbstractSession",false,loader);
      Class<?> code=Class.forName("com.antonkarpenko.ffmpegkit.ReturnCode",false,loader);
      Method execute=ff.getMethod("execute",String.class);
      String[] modes=args[2].equals("long")?new String[]{"encode","copy","copy","encode"}:new String[]{"copy","encode"};
      StringBuilder file=new StringBuilder("/data/local/tmp/seven-codec/").append(args[2]);
      for(String mode:modes){
        String out=file+"-"+mode+".mp4";
        String flags=mode.equals("copy")?"-c:a copy -bsf:a aac_adtstoasc":"-c:a aac -b:a 160k";
        String cmd="-y -fflags +genpts -i "+file+".ts -map 0:v:0? -map 0:a:0? -c:v copy "+flags+" -movflags +faststart -f mp4 "+out;
        long t=SystemClock.elapsedRealtime();
        Object obj=execute.invoke(null,cmd);
        Object rc=session.getMethod("getReturnCode").invoke(obj);
        System.out.println("SEVEN_RESULT "+args[2]+" "+mode+" "+code.getMethod("getValue").invoke(rc)+" "+(SystemClock.elapsedRealtime()-t));
        System.out.flush();
      }System.exit(0);
    }catch(Throwable exc){
      while(exc.getCause()!=null)exc=exc.getCause();
      System.out.println("SEVEN_ERROR "+exc.getClass().getName()+" "+exc.getMessage());
      System.exit(2);
    }
  }
}
