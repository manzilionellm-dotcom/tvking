"""Adaptation exclusive du checkout jetable MAX après les correctifs du lecteur."""
import os
from pathlib import Path
import shutil

if os.environ.get('ZUNO_APP_ID') != 'com.sevenmotion.novatube.tv':
    raise SystemExit('Édition incompatible')
app = Path(__file__).resolve().parents[2]
tv = app/'lib/features/tv'
ui = tv/'presentation'
core = tv/'core'
shutil.copyfile(Path(__file__).with_name('max_viewport.dart'), core/'max_viewport.dart')

def edit(p, *changes):
    s = p.read_text()
    for before, after in changes:
        if before not in s:
            raise SystemExit(f'Ancre absente dans {p.name}: {before[:60]}')
        s = s.replace(before,after)
    p.write_text(s)

def viewport(p):
    p.write_text("import '../core/max_viewport.dart';\n" + p.read_text())

# Marge extérieure calculée une seule fois à partir du canevas réel.
shell = ui/'tv_shell.dart'
viewport(shell)
edit(shell, ('''const EdgeInsets.symmetric(
                      horizontal: TvDimens.safeH,
                      vertical: TvDimens.safeV,
                    )''','MaxMetrics.tvSafety(MediaQuery.of(context))'))
hub=ui/'tv_hub_screen.dart'
viewport(hub)
edit(hub,
    ('TvShell(child: page)', '''TvShell(
          applySafeArea: page is! TvLiveScreen &&
              !(CastPlatform.isAndroidHandset && page is TvCinemaScreen), child:page)'''),
    ('''compact ? const EdgeInsets.symmetric(horizontal: 12, vertical: 6) : const EdgeInsets.symmetric(
                          horizontal: TvDimens.safeH,
                          vertical: TvDimens.safeV,
                        )''','''compact ? EdgeInsets.symmetric(
                          horizontal:MaxMetrics.margin(MediaQuery.sizeOf(context)),vertical:6)
                          : MaxMetrics.tvSafety(MediaQuery.of(context))'''),
    ('const TvLogo(width: 110),','const Flexible(child: TvLogo(width: 110)),'),
    ('if (!hasPersonal) ...<Widget>[','if (!hasPersonal && (!compact || MediaQuery.sizeOf(context).height > 440)) ...<Widget>['),
    ('if (compact) Wrap(','''if (compact && MediaQuery.sizeOf(context).height <= 440)
                              const SizedBox.shrink()
                            else if (compact) Wrap('''),
    ('if (header != null) ...<Widget>[','if (header != null && (!compact || MediaQuery.sizeOf(context).height > 440)) ...<Widget>['),
    ('''Text(
                              _hello(context),''','''if (!compact || MediaQuery.sizeOf(context).height > 440) Text(
                              _hello(context),'''),
    ('''Text(
                                    src,
                                    style:''','''Flexible(child: Text(
                                    src, maxLines:1, overflow:TextOverflow.ellipsis,
                                    style:'''),
    ('''color: TvAppTokens.of(context).mutedDim,
                                    ),
                                  ),
                                ],
                              ],
                            ),
                          ],
                        ),''','''color: TvAppTokens.of(context).mutedDim,
                                    ),
                                  )),
                                ],
                              ],
                            ),
                          ],
                        ),'''))
home=ui/'tv_cinematic_home.dart'
viewport(home)
edit(home,
    ('TvAppTokens.of(context).ghost ? TvAppTokens.of(context).bg : TvTokens.bg','TvAppTokens.of(context).bg'),
    ('TvAppTokens.of(context).ghost ? TvAppTokens.of(context).accent : TvTokens.accent','TvAppTokens.of(context).accent'),
    ('''TvAppTokens.of(context).ghost
    ? TvAppTokens.of(context).accentBright
    : TvTokens.accentBright''','TvAppTokens.of(context).accentBright'),
    ('TvAppTokens.of(context).ghost ? TvAppTokens.of(context).onAccent : TvTokens.onAccent','TvAppTokens.of(context).onAccent'),
    ('height: 44,','height: compact ? (MediaQuery.textScalerOf(context).scale(14) + 26).clamp(MaxMetrics.touch, double.infinity).toDouble() : 46,'),
    ('height: heroHeight,','height: heroHeight + (MediaQuery.textScalerOf(context).scale(22) - 22).clamp(0, double.infinity) * 5,'),
    ('alignment: Alignment.centerLeft,','alignment: AlignmentDirectional.centerStart,'),
    ('weight: FontWeight.w300,','weight: FontWeight.w500,'),
    ('compact ? 22 : 40,','compact ? MaxMetrics.heading(MediaQuery.sizeOf(context).width) : 36,'),
    ('Icon(icon, size: 18, color: fg)','Icon(icon, size: MaxMetrics.icon, color: fg)'),
    ('BorderRadius.circular(14)','BorderRadius.circular(MaxMetrics.radius)'))
# Adaptation des mesures et du focus. Les constantes servent aussi aux contrôles vidéo.
edit(core/'tv_dimens.dart',('safeH = 48;', 'safeH = 64;'), ('safeV = 24;', 'safeV = 36;'),
     ('focusAnim = Duration(milliseconds: 180)','focusAnim = Duration(milliseconds: 135)'),
     ('focusGlowBlur = 32;', 'focusGlowBlur = 14;'),('focusElevBlur = 40;', 'focusElevBlur = 20;'),
     ('focusScaleSmall = 1.06;', 'focusScaleSmall = 1.035;'),
     ('focusScaleMedium = 1.04;', 'focusScaleMedium = 1.025;'))
edit(core/'tv_novatube_palette.dart',
     ('static const Color mutedDim = Color(0xFF7D8E8A);',
      '''static const Color classicMutedDim = Color(0xFF7D8E8A);
  static const Color mutedDim = Color(0xFF9AABA8);'''))
edit(core/'tv_focusable.dart',('duration: TvDimens.focusAnim,',
     'duration: MediaQuery.disableAnimationsOf(context) ? Duration.zero : TvDimens.focusAnim,'))
search=ui/'tv_search_screen.dart'
viewport(search)
edit(search,('Timer(const Duration(milliseconds: 250),','Timer(MaxMetrics.searchDelay,'))
# Le Navigator est dans le canevas TV. Une feuille tactile ouvre sa propre
# fenêtre à la résolution disponible au lieu de rapetisser ses icônes.
picker=tv.parent/'cast/presentation/cast_picker_sheet.dart'
picker.write_text("import '../../tv/core/max_viewport.dart';\n"+picker.read_text())
edit(picker, ('builder: (_) => CastPickerSheet(', 'constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width < 1280 ? 1280 : MediaQuery.sizeOf(context).width),\n    builder: (_) => MaxViewport(sheet:true, child: CastPickerSheet('),
    ('noticeMessenger: noticeMessenger,\n    ),','noticeMessenger: noticeMessenger,\n    )),'))

gate=ui/'tv_app.dart'
gate.write_text("import '../../cast/data/cast_platform.dart';\nimport '../core/max_viewport.dart';\n"+gate.read_text())
edit(gate,(''': const TvShell(
            child: kNovatubeTv
                ? TvNovatubeWelcomeScreen()
                : TvActivationScreen(),''',''': TvShell(
            applySafeArea: !CastPlatform.isAndroidHandset,
            child: kNovatubeTv
                ? const MaxViewport(child: TvNovatubeWelcomeScreen())
                : const TvActivationScreen(),'''))
welcome=ui/'tv_novatube_welcome_screen.dart'
viewport(welcome)
edit(welcome,('const TvLogo(width: 300)','TvLogo(width: wide ? 260 : 176)'),
     ('t.display(34, color: t.text)','t.display(MaxMetrics.heading(constraints.maxWidth), color: t.text)'),
     ('padding: const EdgeInsets.symmetric(horizontal: 32, vertical: 28)',
      'padding: EdgeInsets.symmetric(horizontal: wide ? 32 : 14, vertical: wide ? 28 : 16)'),
     ('constraints.maxHeight - 56','(constraints.maxHeight - (wide ? 56 : 32)).clamp(0, double.infinity).toDouble()'),
     ('height: 118,', '''constraints: BoxConstraints(minHeight: AppPlatform.isTv ? 90 : 68),
          alignment:AlignmentDirectional.centerStart,'''),
     ('Icon(icon, size: 40,','Icon(icon, size: AppPlatform.isTv ? 32 : 24,'),
     ('t.ui(\n                    21,','t.ui(\n                    AppPlatform.isTv ? 20 : 16,'))

# La route mobile reprend la taille de la fenêtre. La télé reste en paysage.
edit(gate,('navigatorKey: VoiceNavigation.navigatorKey,',
  'navigatorKey: VoiceNavigation.navigatorKey,\n          navigatorObservers: [if (CastPlatform.isAndroidHandset) MaxRouteOrientation.instance],'))
edit(hub,('MaterialPageRoute<void>(builder: (_) => TvShell(\n          applySafeArea: page is! TvLiveScreen',
  '''MaterialPageRoute<void>(
          settings: (page is TvLiveScreen || page is TvCinemaScreen) ? MaxRouteOrientation.adaptive : null,
          builder: (_) => TvShell(
          applySafeArea: page is! TvLiveScreen'''))
edit(ui/'tv_cinema_screen.dart',('MaterialPageRoute<void>(\n        builder: (_) => TvShell(',
  'MaterialPageRoute<void>(\n        settings:MaxRouteOrientation.adaptive,\n        builder: (_) => TvShell('))
edit(app/'lib/main_tv.dart',('SystemChrome.setPreferredOrientations(<DeviceOrientation>[',
  'SystemChrome.setPreferredOrientations(<DeviceOrientation>[\n        if (CastPlatform.isAndroidHandset) DeviceOrientation.portraitUp,'))

# Corrections vérifiées sur les vues de la première itération. Elles dépendent
# des adaptations précédentes et n'entrent jamais dans le module Flutter commun.
import subprocess
subprocess.run(['git', 'apply', 'android-app/ci/novatube_tv/max-followup.patch'],
               cwd=app.parent, check=True)
