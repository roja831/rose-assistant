class LocalAIStatus {
  final bool available;
  final String host;
  final String? preferredText;
  final String? preferredVision;
  final bool hasVision;
  final List<String> allModels;
  final String hardwareNote;

  const LocalAIStatus({
    required this.available,
    required this.host,
    this.preferredText,
    this.preferredVision,
    required this.hasVision,
    required this.allModels,
    required this.hardwareNote,
  });

  factory LocalAIStatus.fromJson(Map<String, dynamic> json) {
    final ollama = json['ollama'] as Map<String, dynamic>? ?? {};
    return LocalAIStatus(
      available: ollama['available'] == true,
      host: ollama['host'] ?? 'http://127.0.0.1:11434',
      preferredText: ollama['preferred_text'] as String?,
      preferredVision: ollama['preferred_vision'] as String?,
      hasVision: ollama['has_vision'] == true,
      allModels: (ollama['all_models'] as List<dynamic>?)?.map((e) => e.toString()).toList() ?? [],
      hardwareNote: json['hardware_recommendation'] as String? ?? 'RTX 3050 Local AI Mode',
    );
  }
}

class YouTubeTranscriptSegment {
  final double start;
  final double duration;
  final String text;
  final String timestampStr;

  const YouTubeTranscriptSegment({
    required this.start,
    required this.duration,
    required this.text,
    required this.timestampStr,
  });

  factory YouTubeTranscriptSegment.fromJson(Map<String, dynamic> json) {
    final startVal = (json['start'] as num?)?.toDouble() ?? 0.0;
    final totalSec = startVal.toInt();
    final h = totalSec ~/ 3600;
    final m = (totalSec % 3600) ~/ 60;
    final s = totalSec % 60;
    final tStr = h > 0
        ? '${h.toString().padLeft(2, '0')}:${m.toString().padLeft(2, '0')}:${s.toString().padLeft(2, '0')}'
        : '${m.toString().padLeft(2, '0')}:${s.toString().padLeft(2, '0')}';

    return YouTubeTranscriptSegment(
      start: startVal,
      duration: (json['duration'] as num?)?.toDouble() ?? 0.0,
      text: json['text'] as String? ?? '',
      timestampStr: tStr,
    );
  }
}

class YouTubeVisualFrame {
  final int timestamp;
  final String timestampStr;
  final String imagePath;
  final String description;

  const YouTubeVisualFrame({
    required this.timestamp,
    required this.timestampStr,
    required this.imagePath,
    required this.description,
  });

  factory YouTubeVisualFrame.fromJson(Map<String, dynamic> json) {
    return YouTubeVisualFrame(
      timestamp: json['timestamp'] as int? ?? 0,
      timestampStr: json['timestamp_str'] as String? ?? '00:00',
      imagePath: json['image_path'] as String? ?? '',
      description: json['description'] as String? ?? '',
    );
  }
}

class YouTubeFlashcard {
  final String question;
  final String answer;
  final String? timestamp;

  const YouTubeFlashcard({
    required this.question,
    required this.answer,
    this.timestamp,
  });

  factory YouTubeFlashcard.fromJson(Map<String, dynamic> json) {
    return YouTubeFlashcard(
      question: json['question'] as String? ?? '',
      answer: json['answer'] as String? ?? '',
      timestamp: json['timestamp'] as String?,
    );
  }
}

class YouTubeMCQ {
  final String question;
  final List<String> options;
  final String answer;
  final String explanation;

  const YouTubeMCQ({
    required this.question,
    required this.options,
    required this.answer,
    required this.explanation,
  });

  factory YouTubeMCQ.fromJson(Map<String, dynamic> json) {
    return YouTubeMCQ(
      question: json['question'] as String? ?? '',
      options: (json['options'] as List<dynamic>?)?.map((e) => e.toString()).toList() ?? [],
      answer: json['answer'] as String? ?? 'A',
      explanation: json['explanation'] as String? ?? '',
    );
  }
}

class YouTubeGlossaryItem {
  final String term;
  final String definition;

  const YouTubeGlossaryItem({
    required this.term,
    required this.definition,
  });

  factory YouTubeGlossaryItem.fromJson(Map<String, dynamic> json) {
    return YouTubeGlossaryItem(
      term: json['term'] as String? ?? '',
      definition: json['definition'] as String? ?? '',
    );
  }
}

class YouTubeStudyKit {
  final List<YouTubeFlashcard> flashcards;
  final List<YouTubeMCQ> mcqs;
  final List<YouTubeGlossaryItem> glossary;

  const YouTubeStudyKit({
    required this.flashcards,
    required this.mcqs,
    required this.glossary,
  });

  factory YouTubeStudyKit.fromJson(Map<String, dynamic> json) {
    return YouTubeStudyKit(
      flashcards: (json['flashcards'] as List<dynamic>?)
              ?.map((e) => YouTubeFlashcard.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      mcqs: (json['mcqs'] as List<dynamic>?)
              ?.map((e) => YouTubeMCQ.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      glossary: (json['glossary'] as List<dynamic>?)
              ?.map((e) => YouTubeGlossaryItem.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
    );
  }
}

class YouTubeVideoItem {
  final String id;
  final String url;
  final String title;
  final String channel;
  final int durationSeconds;
  final String thumbnailUrl;
  final String status;
  final double progress;
  final String progressMessage;
  final String? errorMessage;
  final String language;
  final String? shortSummary;
  final String? mediumSummary;
  final String? detailedSummary;
  final List<String> keyPoints;
  final YouTubeStudyKit? studyKit;
  final List<YouTubeVisualFrame> visualFrames;
  final List<YouTubeTranscriptSegment> transcript;
  final String? createdAt;
  final String? updatedAt;

  const YouTubeVideoItem({
    required this.id,
    required this.url,
    required this.title,
    required this.channel,
    required this.durationSeconds,
    required this.thumbnailUrl,
    required this.status,
    required this.progress,
    required this.progressMessage,
    this.errorMessage,
    required this.language,
    this.shortSummary,
    this.mediumSummary,
    this.detailedSummary,
    required this.keyPoints,
    this.studyKit,
    required this.visualFrames,
    required this.transcript,
    this.createdAt,
    this.updatedAt,
  });

  bool get isCompleted => status.toLowerCase() == 'completed';
  bool get isFailed => status.toLowerCase() == 'failed';
  bool get isProcessing => !isCompleted && !isFailed;

  String get formattedDuration {
    final h = durationSeconds ~/ 3600;
    final m = (durationSeconds % 3600) ~/ 60;
    final s = durationSeconds % 60;
    if (h > 0) return '${h}h ${m}m';
    if (m > 0) return '${m}m ${s}s';
    return '${s}s';
  }

  factory YouTubeVideoItem.fromJson(Map<String, dynamic> json) {
    return YouTubeVideoItem(
      id: json['id'] as String? ?? '',
      url: json['url'] as String? ?? '',
      title: json['title'] as String? ?? 'YouTube Video',
      channel: json['channel'] as String? ?? 'YouTube Creator',
      durationSeconds: (json['duration_seconds'] as num?)?.toInt() ?? 0,
      thumbnailUrl: json['thumbnail_url'] as String? ?? '',
      status: json['status'] as String? ?? 'queued',
      progress: (json['progress'] as num?)?.toDouble() ?? 0.0,
      progressMessage: json['progress_message'] as String? ?? '',
      errorMessage: json['error_message'] as String?,
      language: json['language'] as String? ?? 'en',
      shortSummary: json['short_summary'] as String?,
      mediumSummary: json['medium_summary'] as String?,
      detailedSummary: json['detailed_summary'] as String?,
      keyPoints: (json['key_points'] as List<dynamic>?)?.map((e) => e.toString()).toList() ?? [],
      studyKit: json['study_kit'] != null ? YouTubeStudyKit.fromJson(json['study_kit'] as Map<String, dynamic>) : null,
      visualFrames: (json['visual_frames'] as List<dynamic>?)
              ?.map((e) => YouTubeVisualFrame.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      transcript: (json['transcript'] as List<dynamic>?)
              ?.map((e) => YouTubeTranscriptSegment.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      createdAt: json['created_at'] as String?,
      updatedAt: json['updated_at'] as String?,
    );
  }
}

class YouTubeSourceCitation {
  final String timestamp;
  final int seconds;
  final String snippet;

  const YouTubeSourceCitation({
    required this.timestamp,
    required this.seconds,
    required this.snippet,
  });

  factory YouTubeSourceCitation.fromJson(Map<String, dynamic> json) {
    return YouTubeSourceCitation(
      timestamp: json['timestamp'] as String? ?? '00:00',
      seconds: (json['seconds'] as num?)?.toInt() ?? 0,
      snippet: json['snippet'] as String? ?? '',
    );
  }
}

class YouTubeChatMessage {
  final String id;
  final String question;
  final String answer;
  final List<YouTubeSourceCitation> sources;
  final String createdAt;

  const YouTubeChatMessage({
    required this.id,
    required this.question,
    required this.answer,
    required this.sources,
    required this.createdAt,
  });

  factory YouTubeChatMessage.fromJson(Map<String, dynamic> json) {
    return YouTubeChatMessage(
      id: json['id'] as String? ?? '',
      question: json['question'] as String? ?? '',
      answer: json['answer'] as String? ?? '',
      sources: (json['sources'] as List<dynamic>?)
              ?.map((e) => YouTubeSourceCitation.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      createdAt: json['created_at'] as String? ?? '',
    );
  }
}
