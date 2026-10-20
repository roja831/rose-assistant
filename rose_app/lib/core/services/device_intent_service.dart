import 'package:url_launcher/url_launcher.dart';
import 'package:android_intent_plus/android_intent.dart';
import 'dart:io';

class DeviceIntentService {
  static final DeviceIntentService instance = DeviceIntentService._();
  DeviceIntentService._();

  Future<bool> makePhoneCall(String phoneNumber) async {
    final uri = Uri.parse('tel:${Uri.encodeComponent(phoneNumber)}');
    if (await canLaunchUrl(uri)) {
      return await launchUrl(uri);
    }
    return false;
  }

  Future<bool> sendSms(String phone, {String? message}) async {
    final uri = Uri.parse(
      message != null 
        ? 'sms:$phone?body=${Uri.encodeComponent(message)}'
        : 'sms:$phone'
    );
    if (await canLaunchUrl(uri)) {
      return await launchUrl(uri);
    }
    return false;
  }

  Future<bool> openYouTube(String query, {bool playImmediately = false}) async {
    if (Platform.isAndroid) {
      try {
        if (playImmediately) {
          final intent = AndroidIntent(
            action: 'android.intent.action.VIEW',
            data: 'https://www.youtube.com/results?search_query=${Uri.encodeComponent(query)}',
            package: 'com.google.android.youtube',
          );
          await intent.launch();
        } else {
          final intent = AndroidIntent(
            action: 'android.intent.action.SEARCH',
            package: 'com.google.android.youtube',
            arguments: {'query': query},
          );
          await intent.launch();
        }
        return true;
      } catch (e) {
        // Fallback to web
      }
    }
    
    final uri = Uri.parse('https://www.youtube.com/results?search_query=${Uri.encodeComponent(query)}');
    if (await canLaunchUrl(uri)) {
      return await launchUrl(uri, mode: LaunchMode.externalApplication);
    }
    return false;
  }

  Future<bool> playYouTubeVideo(String videoId) async {
    final uri = Uri.parse('https://www.youtube.com/watch?v=$videoId');
    if (await canLaunchUrl(uri)) {
      return await launchUrl(uri, mode: LaunchMode.externalApplication);
    }
    return false;
  }

  Future<bool> playYouTubeMusic(String query) async {
    final searchQuery = '$query music';
    return await openYouTube(searchQuery, playImmediately: true);
  }

  Future<bool> openMaps(String destination, {String? mode}) async {
    String uriStr;
    
    if (Platform.isAndroid) {
      try {
        String action = 'google.navigation:q=${Uri.encodeComponent(destination)}';
        if (mode == 'walk') {
          action += '&mode=w';
        } else if (mode == 'transit') {
          action += '&mode=r';
        }
        
        final intent = AndroidIntent(
          action: 'action_view',
          data: action,
          package: 'com.google.android.apps.maps',
        );
        await intent.launch();
        return true;
      } catch (e) {
        // Fallback
      }
    }

    uriStr = 'https://www.google.com/maps/dir/?api=1&destination=${Uri.encodeComponent(destination)}';
    if (mode != null) {
      uriStr += '&travelmode=$mode';
    }
    
    final uri = Uri.parse(uriStr);
    if (await canLaunchUrl(uri)) {
      return await launchUrl(uri, mode: LaunchMode.externalApplication);
    }
    return false;
  }

  Future<bool> findNearby(String type, {double radiusKm = 5}) async {
    final uri = Uri.parse(
      'https://www.google.com/maps/search/$type/@?radius=$radiusKm'
    );
    if (await canLaunchUrl(uri)) {
      return await launchUrl(uri, mode: LaunchMode.externalApplication);
    }
    return false;
  }

  Future<bool> lockScreen() async {
    if (Platform.isAndroid) {
      try {
        const intent = AndroidIntent(
          action: 'android.settings.DISPLAY_SETTINGS',
        );
        await intent.launch();
        return true;
      } catch (e) {
        return false;
      }
    }
    return false;
  }

  Future<bool> openApp(String packageName) async {
    if (Platform.isAndroid) {
      try {
        final intent = AndroidIntent(
          action: 'android.intent.action.MAIN',
          package: packageName,
        );
        await intent.launch();
        return true;
      } catch (e) {
        return false;
      }
    }
    return false;
  }

  Future<bool> openSettings() async {
    if (Platform.isAndroid) {
      try {
        const intent = AndroidIntent(
          action: 'android.settings.SETTINGS',
        );
        await intent.launch();
        return true;
      } catch (e) {
        return false;
      }
    }
    return false;
  }

  Future<bool> composeEmail(String to, {String? subject, String? body}) async {
    final uri = Uri(
      scheme: 'mailto',
      path: to,
      queryParameters: {
        if (subject != null) 'subject': subject,
        if (body != null) 'body': body,
      },
    );
    if (await canLaunchUrl(uri)) {
      return await launchUrl(uri);
    }
    return false;
  }
}
