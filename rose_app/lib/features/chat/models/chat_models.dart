enum MessageRole { user, assistant }
enum MessageType { text, voice, file, image }
enum ExportFormat { pdf, docx, pptx }

class ConversationModel {
  final String id;
  final String title;
  final DateTime createdAt;
  final DateTime updatedAt;
  final String? lastMessage;

  const ConversationModel({
    required this.id,
    required this.title,
    required this.createdAt,
    required this.updatedAt,
    this.lastMessage,
  });

  factory ConversationModel.fromJson(Map<String, dynamic> json) => ConversationModel(
    id: json['id'],
    title: json['title'] ?? 'New Chat',
    createdAt: DateTime.parse(json['created_at']),
    updatedAt: DateTime.parse(json['updated_at']),
    lastMessage: json['last_message'],
  );

  ConversationModel copyWith({String? title, DateTime? updatedAt, String? lastMessage}) =>
      ConversationModel(
        id: id,
        title: title ?? this.title,
        createdAt: createdAt,
        updatedAt: updatedAt ?? this.updatedAt,
        lastMessage: lastMessage ?? this.lastMessage,
      );
}

class MessageModel {
  final String id;
  final String conversationId;
  final MessageRole role;
  final MessageType type;
  final String content;
  final String? audioUrl;
  final String? fileUrl;
  final String? fileName;
  final DateTime createdAt;
  final String? replyToId;
  final String? replyToContent;

  const MessageModel({
    required this.id,
    required this.conversationId,
    required this.role,
    required this.type,
    required this.content,
    this.audioUrl,
    this.fileUrl,
    this.fileName,
    required this.createdAt,
    this.replyToId,
    this.replyToContent,
  });

  factory MessageModel.fromJson(Map<String, dynamic> json) => MessageModel(
    id: json['id'],
    conversationId: json['conversation_id'],
    role: json['role'] == 'user' ? MessageRole.user : MessageRole.assistant,
    type: _typeFromString(json['type']),
    content: json['content'],
    audioUrl: json['audio_url'],
    fileUrl: json['file_url'],
    fileName: json['file_name'],
    createdAt: DateTime.parse(json['created_at']),
    replyToId: json['reply_to_id'],
    replyToContent: json['reply_to_content'],
  );

  static MessageType _typeFromString(String? s) {
    switch (s) {
      case 'voice': return MessageType.voice;
      case 'file': return MessageType.file;
      case 'image': return MessageType.image;
      default: return MessageType.text;
    }
  }

  MessageModel copyWith({
    String? content,
    String? audioUrl,
    String? fileUrl,
    String? fileName,
    String? replyToId,
    String? replyToContent,
  }) {
    return MessageModel(
      id: id,
      conversationId: conversationId,
      role: role,
      type: type,
      content: content ?? this.content,
      audioUrl: audioUrl ?? this.audioUrl,
      fileUrl: fileUrl ?? this.fileUrl,
      fileName: fileName ?? this.fileName,
      createdAt: createdAt,
      replyToId: replyToId ?? this.replyToId,
      replyToContent: replyToContent ?? this.replyToContent,
    );
  }

  Map<String, dynamic> toJson() => {
    'id': id,
    'conversation_id': conversationId,
    'role': role == MessageRole.user ? 'user' : 'assistant',
    'type': type.name,
    'content': content,
    'audio_url': audioUrl,
    'file_url': fileUrl,
    'file_name': fileName,
    'created_at': createdAt.toIso8601String(),
    'reply_to_id': replyToId,
    'reply_to_content': replyToContent,
  };
}
