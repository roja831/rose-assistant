import 'package:flutter_test/flutter_test.dart';

import 'package:rose_app/features/chat/models/chat_models.dart';

void main() {
  group('ConversationModel', () {
    test('parses backend JSON', () {
      final conv = ConversationModel.fromJson({
        'id': 'main',
        'title': 'New Chat',
        'created_at': '2026-08-30T10:00:00Z',
        'updated_at': '2026-08-30T12:00:00Z',
        'last_message': 'Hello!',
      });
      expect(conv.id, 'main');
      expect(conv.title, 'New Chat');
      expect(conv.lastMessage, 'Hello!');
      expect(conv.updatedAt.isAfter(conv.createdAt), isTrue);
    });

    test('copyWith keeps identity but updates fields', () {
      final conv = ConversationModel.fromJson({
        'id': 'main',
        'title': 'Old',
        'created_at': '2026-08-30T10:00:00Z',
        'updated_at': '2026-08-30T10:00:00Z',
      });
      final renamed = conv.copyWith(title: 'Renamed');
      expect(renamed.id, conv.id);
      expect(renamed.title, 'Renamed');
      expect(conv.title, 'Old');
    });
  });

  group('MessageModel', () {
    test('parses user + assistant roles', () {
      final user = MessageModel.fromJson({
        'id': 'u1',
        'conversation_id': 'main',
        'role': 'user',
        'type': 'text',
        'content': 'hi',
        'created_at': '2026-08-30T10:00:00Z',
      });
      final ai = MessageModel.fromJson({
        'id': 'a1',
        'conversation_id': 'main',
        'role': 'assistant',
        'type': 'voice',
        'content': 'hello',
        'audio_url': '/static/audio/x.m4a',
        'created_at': '2026-08-30T10:00:01Z',
      });
      expect(user.role, MessageRole.user);
      expect(ai.role, MessageRole.assistant);
      expect(ai.type, MessageType.voice);
      expect(ai.audioUrl, '/static/audio/x.m4a');
    });

    test('unknown type falls back to text', () {
      final m = MessageModel.fromJson({
        'id': 'x',
        'conversation_id': 'main',
        'role': 'assistant',
        'type': 'hologram',
        'content': '',
        'created_at': '2026-08-30T10:00:00Z',
      });
      expect(m.type, MessageType.text);
    });

    test('copyWith streams content without losing identity', () {
      final m = MessageModel.fromJson({
        'id': 'a1',
        'conversation_id': 'main',
        'role': 'assistant',
        'type': 'text',
        'content': 'Hello',
        'created_at': '2026-08-30T10:00:00Z',
      });
      // Simulates a streaming reply growing one token at a time.
      final grown = m.copyWith(content: 'Hello, how');
      final finalMsg = grown.copyWith(content: 'Hello, how are you?');
      expect(finalMsg.id, m.id);
      expect(finalMsg.role, MessageRole.assistant);
      expect(finalMsg.content, 'Hello, how are you?');
      expect(m.content, 'Hello'); // original untouched
    });

    test('round-trips through toJson', () {
      final m = MessageModel.fromJson({
        'id': 'y',
        'conversation_id': 'main',
        'role': 'user',
        'type': 'file',
        'content': 'doc',
        'file_name': 'a.pdf',
        'file_url': '/static/exports/a.pdf',
        'reply_to_id': 'aid',
        'reply_to_content': 'quote',
        'created_at': '2026-08-30T10:00:00Z',
      });
      final back = MessageModel.fromJson(m.toJson());
      expect(back.id, m.id);
      expect(back.role, m.role);
      expect(back.type, m.type);
      expect(back.replyToContent, 'quote');
      expect(back.createdAt, m.createdAt);
    });
  });
}