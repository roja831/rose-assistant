class ExtractedItem {
  final String id;
  final String category;
  final String content;
  final Map<String, dynamic>? rawData;
  final double confidence;
  final String status;
  final String source;
  final DateTime createdAt;

  ExtractedItem({
    required this.id,
    required this.category,
    required this.content,
    this.rawData,
    required this.confidence,
    required this.status,
    required this.source,
    required this.createdAt,
  });

  factory ExtractedItem.fromJson(Map<String, dynamic> json) {
    return ExtractedItem(
      id: json['id'],
      category: json['category'],
      content: json['content'],
      rawData: json['raw_data'] != null ? Map<String, dynamic>.from(json['raw_data']) : null,
      confidence: (json['confidence'] ?? 0.0).toDouble(),
      status: json['status'] ?? 'pending',
      source: json['source'] ?? 'chat',
      createdAt: DateTime.parse(json['created_at']),
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'id': id,
      'category': category,
      'content': content,
      'raw_data': rawData,
      'confidence': confidence,
      'status': status,
      'source': source,
      'created_at': createdAt.toIso8601String(),
    };
  }
}
