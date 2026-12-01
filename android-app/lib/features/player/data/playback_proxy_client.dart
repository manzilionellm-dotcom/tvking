// Connexion amont du relais REC : le choix est celui de l'ouverture du
// média, même si son manifeste ou une redirection utilise un autre CDN.
import 'dart:io';

import '../domain/playback_network_config.dart';

/// Applique une route à CE client seulement. Sans route, on ne change aucun
/// paramètre : le direct et les enregistrements existants restent inchangés.
/// Les appels au panel, les mises à jour et le Cast n'utilisent pas ce client.
void configurePlaybackProxy(HttpClient client, Map<String, Object?>? route) {
  if (route == null) return;
  if (route['invalid'] == true) {
    throw const HttpException('Configuration du relais indisponible');
  }
  final host = route['host'] as String;
  final port = route['port'] as int;
  final username = route['username'] as String? ?? '';
  final password = route['password'] as String? ?? '';
  // La configuration validée ne contient ni espaces ni séparateur PAC.
  // Les crochets rendent une adresse IPv6 non ambiguë avec son port.
  final authority = host.contains(':') && !host.startsWith('[')
      ? '[$host]:$port'
      : '$host:$port';
  client.findProxy = (uri) =>
      PlaybackNetworkConfig.isRemoteHttpUrl(uri.toString())
      ? 'PROXY $authority'
      : 'DIRECT';

  if (username.isEmpty) return;
  // Répondre uniquement à une demande DU proxy prévu. Ne jamais poser
  // Authorization/Proxy-Authorization dans les en-têtes du flux lui-même.
  // Une seule tentative suffit : le client conserve ensuite ses credentials.
  // Même un relais qui change de realm après un refus ne crée pas de boucle.
  var attempted = false;
  client.authenticateProxy = (askedHost, askedPort, scheme, realm) async {
    if (PlaybackNetworkConfig.normalizeHost(askedHost) !=
            PlaybackNetworkConfig.normalizeHost(host) ||
        askedPort != port ||
        scheme.toLowerCase() != 'basic' ||
        attempted) {
      return false;
    }
    attempted = true;
    client.addProxyCredentials(
      askedHost,
      askedPort,
      realm ?? '',
      HttpClientBasicCredentials(username, password),
    );
    return true;
  };
}
