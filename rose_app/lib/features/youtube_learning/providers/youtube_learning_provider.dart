import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_service.dart';
import '../models/youtube_models.dart';

final localAiStatusProvider = FutureProvider<LocalAIStatus>((ref) async {
  try {
    final res = await ApiService.instance.get('/api/modules/youtube-learning/status');
    return LocalAIStatus.fromJson(res.data);
  } catch (_) {
    return const LocalAIStatus(
      available: false,
      host: 'http://127.0.0.1:11434',
      hasVision: false,
      allModels: [],
      hardwareNote: 'RTX 3050 (4GB VRAM): Local AI Mode',
    );
  }
});

final youtubeVideosProvider = FutureProvider<List<YouTubeVideoItem>>((ref) async {
  try {
    final res = await ApiService.instance.get('/api/modules/youtube-learning/videos');
    final list = res.data['videos'] as List? ?? [];
    return list.map((e) => YouTubeVideoItem.fromJson(e as Map<String, dynamic>)).toList();
  } catch (_) {
    return [];
  }
});

final selectedVideoProvider = FutureProvider.family<YouTubeVideoItem?, String>((ref, videoId) async {
  try {
    final res = await ApiService.instance.get('/api/modules/youtube-learning/videos/$videoId');
    if (res.data['video'] != null) {
      return YouTubeVideoItem.fromJson(res.data['video'] as Map<String, dynamic>);
    }
  } catch (_) {}
  return null;
});

final videoChatHistoryProvider = FutureProvider.family<List<YouTubeChatMessage>, String>((ref, videoId) async {
  try {
    final res = await ApiService.instance.get('/api/modules/youtube-learning/videos/$videoId/chat-history');
    final list = res.data['chats'] as List? ?? [];
    return list.map((e) => YouTubeChatMessage.fromJson(e as Map<String, dynamic>)).toList();
  } catch (_) {
    return [];
  }
});

class YouTubeLearningNotifier {
  static Future<Map<String, dynamic>?> analyzeVideo(String url, {bool force = false}) async {
    try {
      final res = await ApiService.instance.post(
        '/api/modules/youtube-learning/analyze',
        data: {'url': url.trim(), 'force_reanalyze': force},
      );
      return res.data as Map<String, dynamic>?;
    } catch (e) {
      return null;
    }
  }

  static Future<YouTubeChatMessage?> askQuestion(String videoId, String question) async {
    try {
      final res = await ApiService.instance.post(
        '/api/modules/youtube-learning/videos/$videoId/ask',
        data: {'question': question.trim()},
      );
      return YouTubeChatMessage.fromJson(res.data as Map<String, dynamic>);
    } catch (_) {
      return null;
    }
  }

  static Future<bool> retryVideo(String videoId) async {
    try {
      await ApiService.instance.post('/api/modules/youtube-learning/videos/$videoId/retry');
      return true;
    } catch (_) {
      return false;
    }
  }

  static Future<bool> deleteVideo(String videoId) async {
    try {
      await ApiService.instance.delete('/api/modules/youtube-learning/videos/$videoId');
      return true;
    } catch (_) {
      return false;
    }
  }
}
