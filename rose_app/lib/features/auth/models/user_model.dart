class UserModel {
  final String id;
  final String fullName;
  final String username;
  final String email;
  final bool isOnboarded;
  final String? aiName;
  final String? userNickname;
  final String? voiceId;
  final double voiceSpeed;
  final String? gender;
  final String? clothingSize;
  final bool dailyCheckinEnabled;
  final String? dailyCheckinTime;
  final bool dailyBriefingCallEnabled;
  final String? dailyBriefingCallTime;
  final bool readAloudReply;
  final String wakeWord;
  final bool wakeWordEnabled;
  final String? location;
  final String defaultReminderChannel;

  const UserModel({
    required this.id,
    required this.fullName,
    required this.username,
    required this.email,
    this.isOnboarded = false,
    this.aiName,
    this.userNickname,
    this.voiceId,
    this.voiceSpeed = 1.0,
    this.gender,
    this.clothingSize,
    this.dailyCheckinEnabled = false,
    this.dailyCheckinTime,
    this.dailyBriefingCallEnabled = false,
    this.dailyBriefingCallTime,
    this.readAloudReply = false,
    this.wakeWord = 'wake up rose',
    this.wakeWordEnabled = false,
    this.location,
    this.defaultReminderChannel = 'call',
  });

  factory UserModel.fromJson(Map<String, dynamic> json) => UserModel(
        id: json['id'] ?? '',
        fullName: json['full_name'] ?? '',
        username: json['username'] ?? '',
        email: json['email'] ?? '',
        isOnboarded: json['is_onboarded'] ?? false,
        aiName: json['ai_name'],
        userNickname: json['user_nickname'],
        voiceId: json['voice_id'],
        voiceSpeed: (json['voice_speed'] ?? 1.0).toDouble(),
        gender: json['gender'],
        clothingSize: json['clothing_size'],
        dailyCheckinEnabled: json['daily_checkin_enabled'] ?? false,
        dailyCheckinTime: json['daily_checkin_time'],
        dailyBriefingCallEnabled: json['daily_briefing_call_enabled'] ?? false,
        dailyBriefingCallTime: json['daily_briefing_call_time'],
        readAloudReply: json['read_aloud_reply'] ?? false,
        wakeWord: json['wake_word'] ?? 'wake up rose',
        wakeWordEnabled: json['wake_word_enabled'] ?? false,
        location: json['location'],
        defaultReminderChannel: json['default_reminder_channel'] ?? 'call',
      );

  Map<String, dynamic> toJson() => {
        'id': id,
        'full_name': fullName,
        'username': username,
        'email': email,
        'is_onboarded': isOnboarded,
        'ai_name': aiName,
        'user_nickname': userNickname,
        'voice_id': voiceId,
        'voice_speed': voiceSpeed,
        'gender': gender,
        'clothing_size': clothingSize,
        'daily_checkin_enabled': dailyCheckinEnabled,
        'daily_checkin_time': dailyCheckinTime,
        'daily_briefing_call_enabled': dailyBriefingCallEnabled,
        'daily_briefing_call_time': dailyBriefingCallTime,
        'read_aloud_reply': readAloudReply,
        'wake_word': wakeWord,
        'wake_word_enabled': wakeWordEnabled,
        'location': location,
        'default_reminder_channel': defaultReminderChannel,
      };

  UserModel copyWith({
    String? id,
    String? fullName,
    String? username,
    String? email,
    bool? isOnboarded,
    String? aiName,
    String? userNickname,
    String? voiceId,
    double? voiceSpeed,
    String? gender,
    String? clothingSize,
    bool? dailyCheckinEnabled,
    String? dailyCheckinTime,
    bool? dailyBriefingCallEnabled,
    String? dailyBriefingCallTime,
    bool? readAloudReply,
    String? wakeWord,
    bool? wakeWordEnabled,
    String? location,
    String? defaultReminderChannel,
  }) {
    return UserModel(
      id: id ?? this.id,
      fullName: fullName ?? this.fullName,
      username: username ?? this.username,
      email: email ?? this.email,
      isOnboarded: isOnboarded ?? this.isOnboarded,
      aiName: aiName ?? this.aiName,
      userNickname: userNickname ?? this.userNickname,
      voiceId: voiceId ?? this.voiceId,
      voiceSpeed: voiceSpeed ?? this.voiceSpeed,
      gender: gender ?? this.gender,
      clothingSize: clothingSize ?? this.clothingSize,
      dailyCheckinEnabled: dailyCheckinEnabled ?? this.dailyCheckinEnabled,
      dailyCheckinTime: dailyCheckinTime ?? this.dailyCheckinTime,
      dailyBriefingCallEnabled: dailyBriefingCallEnabled ?? this.dailyBriefingCallEnabled,
      dailyBriefingCallTime: dailyBriefingCallTime ?? this.dailyBriefingCallTime,
      readAloudReply: readAloudReply ?? this.readAloudReply,
      wakeWord: wakeWord ?? this.wakeWord,
      wakeWordEnabled: wakeWordEnabled ?? this.wakeWordEnabled,
      location: location ?? this.location,
      defaultReminderChannel: defaultReminderChannel ?? this.defaultReminderChannel,
    );
  }
}

class AuthState {
  final bool isLoggedIn;
  final bool isOnboarded;
  final UserModel? user;
  final String? error;

  const AuthState({
    this.isLoggedIn = false,
    this.isOnboarded = false,
    this.user,
    this.error,
  });
}
