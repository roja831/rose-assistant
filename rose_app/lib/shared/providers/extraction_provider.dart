import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:rose_app/shared/models/extracted_item.dart';
import 'package:rose_app/core/network/api_service.dart';
import 'package:rose_app/features/chat/providers/chat_provider.dart';

final extractionsProvider = StateNotifierProvider<ExtractionsNotifier, List<ExtractedItem>>((ref) {
  return ExtractionsNotifier(ref);
});

class ExtractionsNotifier extends StateNotifier<List<ExtractedItem>> {
  final _apiService = ApiService.instance;
  final Ref _ref;

  ExtractionsNotifier(this._ref) : super([]) {
    fetchPendingExtractions();
    _listenToWebSockets();
  }

  void _listenToWebSockets() {
    _ref.listen(chatIntentProvider, (previous, next) {
      if (next.hasValue) {
        // Next value is an intent string (e.g. 'task', 'habit'). 
        // We just refresh the extractions whenever any extraction completes.
        fetchPendingExtractions();
      }
    });
  }

  Future<void> fetchPendingExtractions() async {
    try {
      final response = await _apiService.get('/api/modules/extractions?status=pending');
      final data = response.data['extractions'] as List;
      state = data.map((json) => ExtractedItem.fromJson(json)).toList();
    } catch (e) {
      debugPrint('Error fetching extractions: $e');
    }
  }

  Future<void> dismissExtraction(String id) async {
    try {
      await _apiService.post('/api/modules/extractions/$id/dismiss', data: {});
      state = state.where((item) => item.id != id).toList();
    } catch (e) {
      debugPrint('Error dismissing extraction: $e');
    }
  }

  Future<void> confirmExtraction(String id) async {
    try {
      await _apiService.post('/api/modules/extractions/$id/confirm', data: {});
      state = state.where((item) => item.id != id).toList();
    } catch (e) {
      debugPrint('Error confirming extraction: $e');
    }
  }
}
