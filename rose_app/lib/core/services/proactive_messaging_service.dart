import 'package:url_launcher/url_launcher.dart';
import 'package:flutter/services.dart';
import 'package:flutter/foundation.dart';
import 'proactive_location_service.dart';

enum MessageChannel {
  whatsapp,
  sms,
  phone,
  telegram,
}

extension MessageChannelExtension on MessageChannel {
  String get value {
    switch (this) {
      case MessageChannel.whatsapp:
        return 'whatsapp';
      case MessageChannel.sms:
        return 'sms';
      case MessageChannel.phone:
        return 'phone';
      case MessageChannel.telegram:
        return 'telegram';
    }
  }

  String get displayName {
    switch (this) {
      case MessageChannel.whatsapp:
        return 'WhatsApp';
      case MessageChannel.sms:
        return 'SMS';
      case MessageChannel.phone:
        return 'Phone Call';
      case MessageChannel.telegram:
        return 'Telegram';
    }
  }
}

class ProactiveMessagingService {
  static final ProactiveMessagingService instance = ProactiveMessagingService._();
  ProactiveMessagingService._();

  /// Arm the accessibility auto-tap right before opening the WhatsApp deep
  /// link. If the accessibility service isn't enabled, this is a no-op and the
  /// user just taps Send manually (safe fallback).
  Future<void> _armAccessibilityForSend() async {
    try {
      const channel = MethodChannel('rose/audio');
      await channel.invokeMethod('armAccessibilityForSend');
    } catch (e) {
      debugPrint('[ProactiveMessaging] Could not arm a11y: $e');
    }
  }

  Future<bool> sendWhatsAppMessage(
    String phoneNumber, {
    String? message,
  }) async {
    if (!isValidPhone(phoneNumber)) {
      debugPrint('[ProactiveMessaging] Refusing WhatsApp send: invalid phone "$phoneNumber"');
      return false;
    }
    await _armAccessibilityForSend();
    try {
      String urlStr;

      final formattedPhone = formatPhoneNumber(phoneNumber);
      final waPhone = formattedPhone.replaceAll(RegExp(r'\D'), '');

      if (message != null && message.isNotEmpty) {
        final encodedMessage = Uri.encodeComponent(message);
        urlStr = 'whatsapp://send?phone=$waPhone&text=$encodedMessage';
      } else {
        urlStr = 'whatsapp://send?phone=$waPhone';
      }

      final uri = Uri.parse(urlStr);

      if (await canLaunchUrl(uri)) {
        return await launchUrl(uri, mode: LaunchMode.externalApplication);
      }

      final webUrl = 'https://wa.me/$phoneNumber';
      if (message != null) {
        final encodedMessage = Uri.encodeComponent(message);
        return await launchUrl(
          Uri.parse('$webUrl?text=$encodedMessage'),
          mode: LaunchMode.externalApplication,
        );
      }

      return await launchUrl(
        Uri.parse(webUrl),
        mode: LaunchMode.externalApplication,
      );
    } catch (e) {
      debugPrint('[ProactiveMessaging] WhatsApp error: $e');
      return false;
    }
  }

  Future<bool> sendWhatsAppLocation(
    String phoneNumber, {
    required double latitude,
    required double longitude,
    String? message,
  }) async {
    if (!isValidPhone(phoneNumber)) {
      debugPrint('[ProactiveMessaging] Refusing WhatsApp location: invalid phone "$phoneNumber"');
      return false;
    }
    try {
      final locationLink = 'https://maps.google.com/?q=$latitude,$longitude';
      final buffer = StringBuffer();

      if (message != null && message.isNotEmpty) {
        buffer.writeln(message);
        buffer.writeln();
      }
      buffer.write('My location: $locationLink');

      return await sendWhatsAppMessage(phoneNumber, message: buffer.toString());
    } catch (e) {
      debugPrint('[ProactiveMessaging] WhatsApp location error: $e');
      return false;
    }
  }

    /// Open a WhatsApp chat for [phoneNumber] and auto-tap the voice/video call
  /// icon (via the accessibility service armed with armAccessibilityForCall).
  ///
  /// IMPORTANT: This opens the chat screen WITHOUT a pre-filled text message.
  /// The accessibility service then taps the call icon in the app bar. A WhatsApp
  /// call intent never carries a text payload — only the phone number and whether
  /// it's a voice or video call.
  Future<bool> initiateWhatsAppCall(String phoneNumber, {bool video = false}) async {
    if (!isValidPhone(phoneNumber)) {
      debugPrint('[ProactiveMessaging] Refusing WhatsApp ${video ? 'video ' : ''}call: invalid phone "$phoneNumber"');
      return false;
    }

    // 1. Try launching direct WhatsApp VoIP call via Contacts Provider
    try {
      const channel = MethodChannel('rose/audio');
      final directSuccess = await channel.invokeMethod<bool>('makeWhatsAppCall', {
        'phone': phoneNumber,
        'video': video,
      }) ?? false;
      if (directSuccess) {
        debugPrint('[ProactiveMessaging] Launched direct WhatsApp VoIP call via Contacts Provider');
        return true;
      }
    } catch (e) {
      debugPrint('[ProactiveMessaging] Direct WhatsApp call invocation: $e');
    }

    // 2. Fallback: Launch WhatsApp chat screen with accessibility service armed to tap call button
    try {
      String cleanDigits = phoneNumber.replaceAll(RegExp(r'\D'), '');
      if (cleanDigits.startsWith('0') && cleanDigits.length == 11) {
        cleanDigits = cleanDigits.substring(1);
      }
      if (!cleanDigits.startsWith('91') && cleanDigits.length == 10) {
        cleanDigits = '91$cleanDigits';
      }
      final number = '+$cleanDigits';

      // Arm accessibility service right before launching chat so it automatically taps the call icon
      try {
        const channel = MethodChannel('rose/audio');
        await channel.invokeMethod<bool>('armAccessibilityForCall', {'video': video});
      } catch (e) {
        debugPrint('[ProactiveMessaging] armAccessibilityForCall failed: $e');
      }

      // Open the chat screen (NO text parameter — this is a call, not a message).
      // WhatsApp shows the voice/video call icons in the app bar once the chat
      // header is rendered. The armed accessibility service taps the correct one.
      final uri = Uri.parse('whatsapp://send?phone=$number');
      if (await canLaunchUrl(uri)) {
        return await launchUrl(uri, mode: LaunchMode.externalApplication);
      }
      // Fallback to web URL (also opens a chat page; a11y still taps the call icon).
      return await launchUrl(
        Uri.parse('https://wa.me/$number'),
        mode: LaunchMode.externalApplication,
      );
    } catch (e) {
      debugPrint('[ProactiveMessaging] WhatsApp call open error: $e');
      return false;
    }
  }

  Future<bool> sendSMS(
    String phoneNumber, {
    String? message,
  }) async {
    // Fully automatic SMS via native SmsManager (no user tap needed).
    if (!isValidPhone(phoneNumber)) {
      debugPrint('[ProactiveMessaging] Refusing SMS: invalid phone "$phoneNumber"');
      return false;
    }
    try {
      const channel = MethodChannel('rose/audio');
      final ok = await channel.invokeMethod<bool>(
        'sendSms',
        {'phone': phoneNumber, 'message': message ?? ''},
      );
      if (ok == true) {
        debugPrint('[ProactiveMessaging] SMS sent silently to $phoneNumber');
        return true;
      }
    } catch (e) {
      debugPrint('[ProactiveMessaging] Native SMS failed, using URI fallback: $e');
    }

    // Fallback: open the SMS app prefilled (one-tap).
    try {
      String urlStr;

      final formattedPhone = formatPhoneNumber(phoneNumber);

      if (message != null && message.isNotEmpty) {
        urlStr = 'sms:$formattedPhone?body=${Uri.encodeComponent(message)}';
      } else {
        urlStr = 'sms:$formattedPhone';
      }

      final uri = Uri.parse(urlStr);

      if (await canLaunchUrl(uri)) {
        return await launchUrl(uri);
      }

      urlStr = 'sms:$phoneNumber';
      return await launchUrl(Uri.parse(urlStr));
    } catch (e) {
      debugPrint('[ProactiveMessaging] SMS error: $e');
      return false;
    }
  }

  Future<bool> makePhoneCall(String phoneNumber, {String? ttsMessage}) async {
    // Normal call: India country code (+91) must be added in front of 10-digit numbers
    phoneNumber = formatPhoneNumber(phoneNumber);
    if (!isValidPhone(phoneNumber)) {
      debugPrint('[ProactiveMessaging] Refusing call: invalid phone "$phoneNumber"');
      return false;
    }
    try {
      const channel = MethodChannel('rose/audio');
      final ok = await channel.invokeMethod<bool>(
        'makeCall',
        {'phone': phoneNumber},
      );
      if (ok == true) {
        if (ttsMessage != null) {
          debugPrint('[ProactiveMessaging] TTS message (pre-call): $ttsMessage');
        }
        debugPrint('[ProactiveMessaging] Call placed silently to $phoneNumber');
        return true;
      }
    } catch (e) {
      debugPrint('[ProactiveMessaging] Native call failed, using URI fallback: $e');
    }

    // Fallback: open the dialer prefilled (one-tap).
    try {
      final uri = Uri.parse('tel:${Uri.encodeComponent(phoneNumber)}');

      if (await canLaunchUrl(uri)) {
        if (ttsMessage != null) {
          debugPrint('[ProactiveMessaging] TTS message (pre-call): $ttsMessage');
        }
        return await launchUrl(uri);
      }

      debugPrint('[ProactiveMessaging] Cannot launch phone call');
      return false;
    } catch (e) {
      debugPrint('[ProactiveMessaging] Phone call error: $e');
      return false;
    }
  }

  Future<bool> sendLocationToContact(
    String contactName,
    MessageChannel channel, {
    required LocationData location,
    String? message,
  }) async {
    final phoneNumber = await _resolveContactPhone(contactName);
    if (phoneNumber == null) {
      debugPrint('[ProactiveMessaging] Could not resolve phone for $contactName');
      return false;
    }

    switch (channel) {
      case MessageChannel.whatsapp:
        return await sendWhatsAppLocation(
          phoneNumber,
          latitude: location.latitude,
          longitude: location.longitude,
          message: message,
        );
      case MessageChannel.sms:
        final locationText = location.toGoogleMapsLink();
        final smsMessage = message != null ? '$message\n$locationText' : locationText;
        return await sendSMS(phoneNumber, message: smsMessage);
      case MessageChannel.phone:
        final locationText = location.toGoogleMapsLink();
        final callMessage = message != null ? '$message. Location: $locationText' : 'Sharing my location: $locationText';
        return await makePhoneCall(phoneNumber, ttsMessage: callMessage);
      case MessageChannel.telegram:
        final locationText = location.toGoogleMapsLink();
        final tgMessage = message != null ? '$message\n$locationText' : locationText;
        return await _sendTelegramMessage(phoneNumber, message: tgMessage);
    }
  }

  Future<bool> sendEmergencyAlert(
    String contactName,
    MessageChannel channel, {
    required LocationData location,
    String? customMessage,
  }) async {
    final message = customMessage ?? 'EMERGENCY! I need help. This is an automated alert from ROSE.';
    return await sendLocationToContact(
      contactName,
      channel,
      location: location,
      message: message,
    );
  }

  Future<String?> _resolveContactPhone(String contactNameOrPhone) async {
    // If a phone number was already resolved (digits/+), use it directly.
    final digits = contactNameOrPhone.replaceAll(RegExp(r'[^\d+]'), '');
    if (digits.isNotEmpty && (digits.length >= 7 || digits.startsWith('+'))) {
      return formatPhoneNumber(digits);
    }

    // TODO: optionally add `contacts_service` for name->phone lookup. Until then,
    // names without a saved alias resolve to null (ROSE asks for the number once
    // and remembers it server-side).
    return null;
  }

  Future<bool> _sendTelegramMessage(String phoneNumber, {String? message}) async {
    try {
      String urlStr;

      final formattedPhone = formatPhoneNumber(phoneNumber);
      final tgPhone = formattedPhone.replaceAll(RegExp(r'\D'), '');

      if (message != null) {
        urlStr = 'tg://resolve?phone=$tgPhone&text=${Uri.encodeComponent(message)}';
      } else {
        urlStr = 'tg://resolve?phone=$tgPhone';
      }

      final uri = Uri.parse(urlStr);
      if (await canLaunchUrl(uri)) {
        return await launchUrl(uri, mode: LaunchMode.externalApplication);
      }

      final webUrl = 'https://t.me/$phoneNumber';
      return await launchUrl(
        Uri.parse(webUrl),
        mode: LaunchMode.externalApplication,
      );
    } catch (e) {
      debugPrint('[ProactiveMessaging] Telegram error: $e');
      return false;
    }
  }

  /// True only when the value looks like a real phone number (≥7 digits).
  /// Guards every send/call path so a contact NAME never reaches the dialer.
  bool isValidPhone(String? value) {
    if (value == null || value.isEmpty) return false;
    final digits = value.replaceAll(RegExp(r'[^\d]'), '');
    return digits.length >= 7;
  }

  String formatPhoneNumber(String phone) {
    final digits = phone.replaceAll(RegExp(r'\D'), '');
    if (digits.length == 10) {
      return '+91$digits';
    } else if (digits.length == 11 && digits.startsWith('0')) {
      return '+91${digits.substring(1)}';
    } else if (digits.length == 12 && digits.startsWith('91')) {
      return '+$digits';
    } else if (phone.startsWith('+')) {
      return '+$digits';
    }
    return digits.length >= 10 ? '+91$digits' : (digits.isNotEmpty ? '+$digits' : phone);
  }

  /// Open the device's native email app with a pre-filled draft.
  /// Uses mailto: deep-link — user reviews and taps Send.
  Future<bool> sendEmail(
    String email, {
    String? subject,
    String? body,
  }) async {
    try {
      final params = <String, String>{};
      if (subject != null && subject.isNotEmpty) {
        params['subject'] = subject;
      }
      if (body != null && body.isNotEmpty) {
        params['body'] = body;
      }

      final queryString = params.entries
          .map((e) => '${Uri.encodeComponent(e.key)}=${Uri.encodeComponent(e.value)}')
          .join('&');

      final uriStr = queryString.isNotEmpty
          ? 'mailto:$email?$queryString'
          : 'mailto:$email';

      final uri = Uri.parse(uriStr);

      if (await canLaunchUrl(uri)) {
        return await launchUrl(uri, mode: LaunchMode.externalApplication);
      }
      debugPrint('[ProactiveMessaging] Cannot launch mailto URI');
      return false;
    } catch (e) {
      debugPrint('[ProactiveMessaging] Email error: $e');
      return false;
    }
  }

  /// Speak [ttsText] into a real audio file and share it to WhatsApp as a voice
  /// note for [phoneNumber].
  ///
  /// The native side (`rose/audio → sendWhatsAppVoiceNote`) synthesises the
  /// speech and hands WhatsApp an `ACTION_SEND` intent carrying the audio, with
  /// the accessibility service armed to tap Send. If that path is unavailable
  /// (very old build / WhatsApp missing) we degrade to opening the WhatsApp chat
  /// with the text so the user still gets the message out.
  Future<bool> sendWhatsAppVoiceNote(
    String phoneNumber, {
    required String ttsText,
    String? contactName,
  }) async {
    if (!isValidPhone(phoneNumber)) {
      debugPrint('[ProactiveMessaging] Refusing voice note: invalid phone "$phoneNumber"');
      return false;
    }
    if (ttsText.trim().isEmpty) {
      debugPrint('[ProactiveMessaging] Refusing voice note: empty text');
      return false;
    }

    // NOTE: no accessibility arming here. TTS synthesis takes seconds, and an
    // early SEND arm would (a) expire before WhatsApp even opens and (b) tap the
    // wrong target. The native layer arms SHARE mode right before it launches
    // WhatsApp — dialog OK first, then the chat's Send button.
    try {
      const channel = MethodChannel('rose/audio');
      final result = await channel.invokeMethod<dynamic>('sendWhatsAppVoiceNote', {
        'phone': formatPhoneNumber(phoneNumber),
        'tts_text': ttsText,
        'contact_name': contactName,
      });
      // Native returns true, or a {success: bool, error: String?} map.
      final ok = result == true || (result is Map && result['success'] == true);
      if (ok) {
        debugPrint('[ProactiveMessaging] Voice note sent via native channel');
        return true;
      }
      debugPrint('[ProactiveMessaging] Native voice note returned: $result');
    } catch (e) {
      debugPrint('[ProactiveMessaging] Native voice note failed, falling back: $e');
    }

    // Fallback: open the WhatsApp chat so the user can record/forward manually.
    debugPrint('[ProactiveMessaging] Voice note fallback: opening WhatsApp chat');
    return await sendWhatsAppMessage(
      phoneNumber,
      message: '🎤 $ttsText',
    );
  }
}
