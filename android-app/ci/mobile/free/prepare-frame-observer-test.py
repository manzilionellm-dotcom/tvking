from pathlib import Path
import sys
file=Path(sys.argv[1])
src=file.read_text()
needle='    super.initState();\n    // Mode Bouclier'
assert src.count(needle)==1
setup=src[src.index('    _fallback = StreamBlockedFallback('):src.index('    )..attach();',src.index('    _fallback = StreamBlockedFallback('))+len('    )..attach();')]
src=src.replace(needle,'''    super.initState();
    if (const bool.fromEnvironment('STANDALONE_FRAME_OBSERVER')) {
      _currentChannel = widget.channel;
      _overlayVisible = false;
      _isBuffering = false;
      _phoneVideo = PhoneVideoPlayer(vod: false, userAgent: () => '7 MOTION');
      _player = Player(platformPlayer: _phoneVideo);
      _playbackEvidence.bind(_player);
      StreamSlot.instance.register(this,label:'7 MOTION test',teardown:() async {});
      unawaited(StreamSlot.instance.claim(this));
      _attachPlayerListeners();
      FALLBACK_SETUP
      return;
    }
    // Mode Bouclier'''.replace('FALLBACK_SETUP',setup),1)
needle='  void dispose() {\n    final bool wasOwner'
assert src.count(needle)==1
src=src.replace(needle,'''  void dispose() {
    if (const bool.fromEnvironment('STANDALONE_FRAME_OBSERVER')) {
      for (final sub in _subs) { sub.cancel(); }
      _fallback.detach();
      StreamSlot.instance.unregister(this);
      unawaited(_player.dispose());
      super.dispose();
      return;
    }
    final bool wasOwner''',1)
file.write_text(src)
