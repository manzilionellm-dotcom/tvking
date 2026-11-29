    // The dedicated API 35 diagnostic records only numeric state and markers.
    private var qaCopySerial = 0
    private var qaFirstOutput: Any? = null
    private fun qaPixel(event: Int, serial: Int, fields: String) {
        android.util.Log.i("SevenMotionPlane","7MPIX e=$event ep=${dartEpoch ?: -1} serial=$serial $fields")
    }
    private fun qaSurface(serial: Int, event: Int) {
        val holder = surfaceView.holder
        val surface = holder.surface
        val area = Rect()
        val screen = IntArray(2)
        val inWindow = IntArray(2)
        surfaceView.getLocationOnScreen(screen)
        surfaceView.getLocationInWindow(inWindow)
        val visible = surfaceView.getGlobalVisibleRect(area)
        val sc = if (Build.VERSION.SDK_INT >= 29 && surfaceView.isAttachedToWindow) surfaceView.surfaceControl else null
        val parent = surfaceView.parent as? android.view.ViewGroup
        val before = qaFirstOutput
        val nativeCounters = if (::player.isInitialized) player.videoDecoderCounters else null
        nativeCounters?.ensureUpdated()
        val box=holder.surfaceFrame
        qaPixel(event,serial, "sid=${System.identityHashCode(surface)} control=${System.identityHashCode(sc)} oid=${System.identityHashCode(before)} " +
            "samesurface=${if(before==null) -1 else if(before===surface) 1 else 0} valid=${if(surface!=null && surface.isValid) 1 else 0} " +
            "ctrvalid=${if(sc?.isValid==true) 1 else 0} width=${box.width()} height=${box.height()} " +
            "sx=${screen[0]} sy=${screen[1]} wx=${inWindow[0]} wy=${inWindow[1]} " +
            "left=${area.left} top=${area.top} right=${area.right} bottom=${area.bottom} rectvisible=${if(visible) 1 else 0} " +
            "viewid=${System.identityHashCode(surfaceView)} parentid=${System.identityHashCode(surfaceView.parent)} " +
            "rank=${parent?.indexOfChild(surfaceView) ?: -1} parentw=${parent?.width ?: -1} parenth=${parent?.height ?: -1} "+
            "viewalpha=${(surfaceView.alpha*1000).toInt()} viewz=${(surfaceView.z*1000).toInt()} " +
            "tx=${(surfaceView.translationX*1000).toInt()} ty=${(surfaceView.translationY*1000).toInt()} hold=${if(holdView.visibility==View.VISIBLE) 1 else 0} " +
            "rendered=${nativeCounters?.renderedOutputBufferCount ?: -1} dropped=${nativeCounters?.droppedBufferCount ?: -1} " +
            "skipped=${nativeCounters?.skippedOutputBufferCount ?: -1} metadata=${renderedFrames.get()}")
    }
    private fun qaReadPixels(serial: Int, mode: Int) {
        if (Build.VERSION.SDK_INT < 34) return
        val target = if (mode==1) surfaceView else surfaceView.rootView
        if (target.width<1 || target.height<1) {
            qaPixel(34,serial,"mode=$mode status=-2 marker=-1 dark=-1")
            return
        }
        val scale = 480.0 / maxOf(target.width,target.height)
        val width = maxOf(1,Math.round(target.width*scale).toInt())
        val height = maxOf(1,Math.round(target.height*scale).toInt())
        val bitmap = Bitmap.createBitmap(width,height,Bitmap.Config.ARGB_8888)
        val completed = PixelCopy.OnPixelCopyFinishedListener { status ->
            var marker = -1
            var dark = -1
            if (status==PixelCopy.SUCCESS) {
                val pixels=IntArray(width*height)
                bitmap.getPixels(pixels,0,width,0,0,width,height)
                marker=NumericFrameMarker.read(pixels,width,height)
                dark=NumericFrameMarker.darkPermille(pixels,width,height)
            }
            bitmap.recycle()
            qaPixel(34,serial,"mode=$mode status=$status marker=$marker dark=$dark w=$width h=$height")
        }
        try {
            if (mode==1) PixelCopy.request(surfaceView,bitmap,completed,frameCopyHandler)
            else {
                val req = PixelCopy.Request.Builder.ofWindow(surfaceView).setDestinationBitmap(bitmap).build()
                PixelCopy.request(req, java.util.concurrent.Executor { command -> frameCopyHandler.post(command) }) {
                    completed.onPixelCopyFinished(it.status)
                }
            }
        } catch (_: IllegalArgumentException) {
            bitmap.recycle()
            qaPixel(34,serial,"mode=$mode status=-3 marker=-1 dark=-1")
        }
    }
    private fun qaSchedulePixelCopies() {
        val epoch=dartEpoch
        qaFirstOutput=null
        for(delay in listOf(250L,1000L,2000L,4000L,6000L,8000L,12000L,18000L,26000L,34000L)) {
            handler.postDelayed({
                if(!released && dartEpoch==epoch) {
                    val serial=++qaCopySerial
                    qaSurface(serial,30)
                    qaReadPixels(serial,1)
                    qaReadPixels(serial,2)
                }
            },delay)
        }
    }
