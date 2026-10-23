import 'dart:async';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';
import '../../../core/services/location_service.dart';
import '../../../core/utils/debug_logger.dart';
import '../models/chat_models.dart';
import '../../auth/providers/auth_provider.dart';

// ─── Intent Stream ───────────────────────────────────────────────────────────

final chatIntentProvider = StreamProvider<String>((ref) {
  return ChatIntentBroadcaster.instance.stream;
});

class ChatIntentBroadcaster {
  static final instance = ChatIntentBroadcaster._();
  ChatIntentBroadcaster._();
  
  final _controller = StreamController<String>.broadcast();
  Stream<String> get stream => _controller.stream;
  
  void emit(String intent) => _controller.add(intent);
}

// ─── Conversation list provider ───────────────────────────────────────────────

final conversationsProvider =
    AsyncNotifierProvider<ConversationsNotifier, List<ConversationModel>>(
        ConversationsNotifier.new);

class ConversationsNotifier extends AsyncNotifier<List<ConversationModel>> {
  final _api = ApiService.instance;

  @override
  Future<List<ConversationModel>> build() async {
    final user = ref.watch(currentUserProvider);
    if (user == null) return [];
    return _fetchConversations();
  }

  Future<List<ConversationModel>> _fetchConversations() async {
    try {
      final res = await _api.get(ApiConstants.conversations);
      return (res.data as List)
          .map((e) => ConversationModel.fromJson(e))
          .toList()
        ..sort((a, b) => b.updatedAt.compareTo(a.updatedAt));
    } catch (e) {
      log.err('Failed to fetch conversations: $e');
      return [];
    }
  }

  Future<ConversationModel> createConversation() async {
    final res = await _api.post(ApiConstants.conversations, data: {'title': 'New Chat'});
    final conv = ConversationModel.fromJson(res.data);
    state = AsyncData([conv, ...state.value ?? []]);
    return conv;
  }

  Future<void> renameConversation(String id, String title) async {
    await _api.patch('${ApiConstants.conversations}/$id', data: {'title': title});
    state = AsyncData(
      state.value!.map((c) => c.id == id ? c.copyWith(title: title) : c).toList(),
    );
  }

  Future<void> deleteConversation(String id) async {
    await _api.delete('${ApiConstants.conversations}/$id');
    state = AsyncData(state.value!.where((c) => c.id != id).toList());
  }

  void updateLastMessage(String id, String message) {
    final current = state.value ?? [];
    final exists = current.any((c) => c.id == id);
    
    if (exists) {
      state = AsyncData(
        current
            .map((c) => c.id == id ? c.copyWith(lastMessage: message, updatedAt: DateTime.now()) : c)
            .toList()
          ..sort((a, b) => b.updatedAt.compareTo(a.updatedAt)),
      );
    } else {
      ref.invalidateSelf();
    }
  }
}

// ─── Messages provider ────────────────────────────────────────────────────────

final messagesProvider = AsyncNotifierProviderFamily<MessagesNotifier,
    List<MessageModel>, String>(MessagesNotifier.new);

class MessagesNotifier extends FamilyAsyncNotifier<List<MessageModel>, String> {
  final _api = ApiService.instance;
  final _uuid = const Uuid();
  CancelToken? _cancelToken;

  void stopReply() {
    _cancelToken?.cancel('User cancelled');
    _cancelToken = null;
  }

  @override
  Future<List<MessageModel>> build(String conversationId) async {
    final user = ref.watch(currentUserProvider);
    if (user == null) return [];
    try {
      final res = await _api.get(
        ApiConstants.messages,
        queryParams: {'conversation_id': conversationId},
      );
      return (res.data as List).map((e) => MessageModel.fromJson(e)).toList();
    } catch (e) {
      log.err('Failed to fetch messages for $conversationId: $e');
      return [];
    }
  }

  /// True while a token stream for the current reply is active.
  bool isStreaming = false;

  /// Latest partial text of the in-progress streaming reply (empty until the
  /// first token arrives).
  String streamingText = '';

  /// Message ID of the currently streaming AI reply.
  String? streamingAiId;

  Future<void> sendTextMessage(String content, {String? replyToId, String? replyToContent}) async {
    final userMsg = MessageModel(
      id: _uuid.v4(),
      conversationId: arg,
      role: MessageRole.user,
      type: MessageType.text,
      content: content,
      createdAt: DateTime.now(),
      replyToId: replyToId,
      replyToContent: replyToContent,
    );

    // Optimistic update — only the user's message is shown until the first
    // streamed token arrives, so we never flash an empty AI bubble.
    state = AsyncData([...state.value ?? [], userMsg]);

    // Streaming AI message placeholder id (lazily created on first token).
    String? aiId;

    void upsertStreaming(String aiContent) {
      aiId ??= _uuid.v4();
      streamingAiId = aiId;
      streamingText = aiContent;
      final List<MessageModel> msgs = [...?state.value];
      final existing = aiId != null ? msgs.indexWhere((m) => m.id == aiId) : -1;
      if (existing >= 0) {
        msgs[existing] = msgs[existing].copyWith(content: aiContent);
      } else {
        msgs.add(MessageModel(
          id: aiId!,
          conversationId: arg,
          role: MessageRole.assistant,
          type: MessageType.text,
          content: aiContent,
          createdAt: DateTime.now(),
        ));
      }
      state = AsyncData(msgs);
    }

    void removePlaceholder() {
      if (aiId == null) return;
      state = AsyncData(
        (state.value ?? []).where((m) => m.id != aiId).toList(),
      );
      aiId = null;
      streamingAiId = null;
      streamingText = '';
    }

    try {
      String payloadContent = content;
      try {
        final loc = await LocationService.getCurrentLocation();
        if (loc != null) {
          payloadContent = '[Context - User Location: $loc]\n$content';
        }
      } catch (_) {}

      _cancelToken = CancelToken();
      isStreaming = true;

      // Try the streaming SSE endpoint FIRST; fall back to the legacy JSON
      // POST if the server is older or the stream fails.
      MessageModel? finalAi;
      String? intent;
      List<String> changedModules = [];
      var streamCompleted = false;

      try {
        await for (final event in _api.streamPost(
          ApiConstants.sendMessage,
          data: {
            'conversation_id': arg,
            'content': payloadContent,
            'type': 'text',
            'reply_to_id': replyToId,
          },
          cancelToken: _cancelToken,
        )) {
          final type = event['type'] as String?;
          if (type == 'thinking') {
            // Server acknowledged immediately — show the typing bubble right away
            // before any token arrives (fixes the 35s white screen).
            upsertStreaming('…');
            _streamScrollCallback?.call();
          } else if (type == 'token') {
            final delta = event['text'] as String? ?? '';
            // Clear the '…' thinking placeholder on first real token
            final base = streamingText == '…' ? '' : streamingText;
            upsertStreaming(base + delta);
            _streamScrollCallback?.call();

          } else if (type == 'done') {
            streamCompleted = true;
            intent = event['intent'] as String?;
            final changed = event['changed_modules'];
            if (changed is List) changedModules = changed.whereType<String>().toList();
            final aiData = event['ai_message'];
            if (aiData is Map<String, dynamic>) {
              finalAi = MessageModel.fromJson(aiData);
            }
            break;
          }
        }
      } on DioException catch (e) {
        if (CancelToken.isCancel(e)) return; // User cancelled
        log.cht('CHAT: SSE stream unavailable, using legacy reply: ${e.type}');
      } catch (e) {
        log.cht('CHAT: SSE stream failed, using legacy reply: $e');
      }

      if (finalAi == null && !streamCompleted) {
        // Legacy fallback: the original full-JSON reply endpoint (unchanged).
        final res = await _api.post(ApiConstants.sendMessage, data: {
          'conversation_id': arg,
          'content': payloadContent,
          'type': 'text',
          'reply_to_id': replyToId,
        }, cancelToken: _cancelToken);
        finalAi = MessageModel.fromJson(res.data['ai_message']);
        intent = res.data['intent'] as String?;
        final changed = res.data['changed_modules'];
        if (changed is List) changedModules = changed.whereType<String>().toList();
      }

      if (finalAi == null) {
        // Neither scheme produced a reply — clean up and surface the error.
        removePlaceholder();
        throw Exception('No response from ROSE backend');
      }

      log.ai('CHAT AI RESPONSE: ${finalAi.content}');
      
      isStreaming = false;
      streamingText = '';
      streamingAiId = null;
      
      // Replace the streaming placeholder with the final server message.
      state = AsyncData([
        ...(state.value ?? []).where((m) {
          if (aiId != null && m.id == aiId) return false;
          return m.id != finalAi!.id;
        }),
        finalAi,
      ]);
      aiId = null;

      if (intent != null && intent.isNotEmpty) {
        ChatIntentBroadcaster.instance.emit(intent);
      }
      for (final module in changedModules) {
        ChatIntentBroadcaster.instance.emit(module);
      }

      // Update conversation list
      ref.read(conversationsProvider.notifier).updateLastMessage(
        arg, finalAi.content.length > 80 ? '${finalAi.content.substring(0, 80)}...' : finalAi.content,
      );
    } on DioException catch (e) {
      if (CancelToken.isCancel(e)) {
        removePlaceholder();
        return; // User cancelled
      }
      // Remove optimistic messages on error
      removePlaceholder();
      state = AsyncData(state.value!.where((m) => m.id != userMsg.id).toList());
      rethrow;
    } catch (e) {
      // Remove optimistic messages on error
      removePlaceholder();
      state = AsyncData(state.value!.where((m) => m.id != userMsg.id).toList());
      rethrow;
    } finally {
      isStreaming = false;
      streamingText = '';
      _cancelToken = null;
    }
  }

  /// Optional hook wired from the chat screen so live streaming content stays
  /// pinned to the bottom without holding a scroll controller here.
  void Function()? _streamScrollCallback;
  set onStreamScroll(void Function() cb) => _streamScrollCallback = cb;

  Future<void> sendVoiceMessage(File audioFile) async {
    final formData = FormData.fromMap({
      'conversation_id': arg,
      'type': 'voice',
      'audio': await MultipartFile.fromFile(audioFile.path, filename: 'voice_message.m4a'),
    });

    final placeholderMsg = MessageModel(
      id: _uuid.v4(),
      conversationId: arg,
      role: MessageRole.user,
      type: MessageType.voice,
      content: '🎤 Transcribing...',
      createdAt: DateTime.now(),
    );

    state = AsyncData([...state.value ?? [], placeholderMsg]);

    try {
      _cancelToken = CancelToken();
      final res = await _api.post(ApiConstants.sendMessage, formData: formData, cancelToken: _cancelToken);
      final userMsg = MessageModel.fromJson(res.data['user_message']);
      final aiMsg = MessageModel.fromJson(res.data['ai_message']);
      state = AsyncData([
        ...state.value!.where((m) => m.id != placeholderMsg.id),
        userMsg,
        aiMsg,
      ]);
      
      final intent = res.data['intent'] as String?;
      if (intent != null && intent.isNotEmpty) {
        ChatIntentBroadcaster.instance.emit(intent);
      }
    } on DioException catch (e) {
      if (CancelToken.isCancel(e)) {
        state = AsyncData(state.value!.where((m) => m.id != placeholderMsg.id).toList());
        return;
      }
      state = AsyncData(state.value!.where((m) => m.id != placeholderMsg.id).toList());
    } catch (_) {
      state = AsyncData(state.value!.where((m) => m.id != placeholderMsg.id).toList());
    } finally {
      _cancelToken = null;
    }
  }

  Future<void> sendFileMessage(File file, String type) async {
    final formData = FormData.fromMap({
      'conversation_id': arg,
      'type': type,
      'file': await MultipartFile.fromFile(file.path, filename: file.path.split('/').last),
    });

    final placeholderUserMsg = MessageModel(
      id: _uuid.v4(),
      conversationId: arg,
      role: MessageRole.user,
      type: type == 'image' ? MessageType.image : MessageType.file,
      content: 'Uploading...',
      fileUrl: file.path, // Temporary local path display
      createdAt: DateTime.now(),
    );

    final placeholderAiMsg = MessageModel(
      id: _uuid.v4(),
      conversationId: arg,
      role: MessageRole.assistant,
      type: MessageType.text,
      content: '…',
      createdAt: DateTime.now(),
    );

    state = AsyncData([...state.value ?? [], placeholderUserMsg, placeholderAiMsg]);
    _streamScrollCallback?.call();

    try {
      _cancelToken = CancelToken();
      final res = await _api.post(
        ApiConstants.uploadFile,
        formData: formData,
        cancelToken: _cancelToken,
        options: Options(
          receiveTimeout: const Duration(minutes: 5),
          sendTimeout: const Duration(seconds: 60),
        ),
      );
      final userMsg = MessageModel.fromJson(res.data['user_message']);
      final aiMsg = MessageModel.fromJson(res.data['ai_message']);
      
      state = AsyncData([
        ...state.value!.where((m) => m.id != placeholderUserMsg.id && m.id != placeholderAiMsg.id),
        userMsg,
        aiMsg,
      ]);

      final intent = res.data['intent'] as String?;
      if (intent != null && intent.isNotEmpty) {
        ChatIntentBroadcaster.instance.emit(intent);
      }

      ref.read(conversationsProvider.notifier).updateLastMessage(
        arg, aiMsg.content.length > 80 ? '${aiMsg.content.substring(0, 80)}...' : aiMsg.content,
      );
    } on DioException catch (e) {
      if (CancelToken.isCancel(e)) {
        state = AsyncData(state.value!.where((m) => m.id != placeholderUserMsg.id && m.id != placeholderAiMsg.id).toList());
        return;
      }
      final errorDetail = e.type == DioExceptionType.receiveTimeout
          ? 'Image analysis timed out on the device. Please try again.'
          : 'Failed to process attachment. Please try again.';
      final failedAiMsg = MessageModel(
        id: placeholderAiMsg.id,
        conversationId: arg,
        role: MessageRole.assistant,
        type: MessageType.text,
        content: errorDetail,
        createdAt: DateTime.now(),
      );
      state = AsyncData([
        ...state.value!.where((m) => m.id != placeholderAiMsg.id),
        failedAiMsg,
      ]);
    } catch (_) {
      final failedAiMsg = MessageModel(
        id: placeholderAiMsg.id,
        conversationId: arg,
        role: MessageRole.assistant,
        type: MessageType.text,
        content: 'Failed to upload attachment. Please try again.',
        createdAt: DateTime.now(),
      );
      state = AsyncData([
        ...state.value!.where((m) => m.id != placeholderAiMsg.id),
        failedAiMsg,
      ]);
    } finally {
      _cancelToken = null;
    }
  }

  Future<String> exportConversation(ExportFormat format, {String? messageId}) async {
    final res = await _api.post(
      ApiConstants.exportChat,
      data: {
        'conversation_id': arg, 
        'format': format.name,
        if (messageId != null) 'message_id': messageId,
      },
    );
    return res.data['download_url'];
  }
}

// ─── Current conversation ID provider ────────────────────────────────────────

final currentConversationIdProvider = StateProvider<String?>((ref) => null);
