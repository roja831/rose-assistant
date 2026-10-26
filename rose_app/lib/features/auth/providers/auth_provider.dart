import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';
import '../../../core/storage/secure_storage.dart';
import '../models/user_model.dart';
import '../../../core/utils/debug_logger.dart';
import '../../chat/providers/chat_provider.dart';
import '../../expenses/screens/expenses_screen.dart';
import '../../medications/screens/medications_screen.dart';
import '../../inventory/screens/inventory_screen.dart';
import '../../timeline/screens/timeline_screen.dart';
import '../../memory/screens/memory_screen.dart';
import '../../news/screens/news_screen.dart';
import '../../reminders/screens/reminders_screen.dart';
import '../../tasks/screens/tasks_screen.dart';

final authStateProvider = AsyncNotifierProvider<AuthNotifier, AuthState>(AuthNotifier.new);

final currentUserProvider = Provider<UserModel?>((ref) {
  return ref.watch(authStateProvider).value?.user;
});

class AuthNotifier extends AsyncNotifier<AuthState> {
  final _storage = AppSecureStorage.instance;
  final _api = ApiService.instance;

  @override
  Future<AuthState> build() async {
    return _checkAuthStatus();
  }

  Future<AuthState> _checkAuthStatus() async {
    try {
      final token = await _storage.read(key: StorageKeys.authToken);
      if (token == null) return const AuthState();

      final res = await _api.get(ApiConstants.userProfile);
      final user = UserModel.fromJson(res.data);
      return AuthState(isLoggedIn: true, isOnboarded: user.isOnboarded, user: user);
    } on DioException catch (e) {
      // Only wipe stored credentials when the server explicitly rejects the
      // token. Transient failures (backend down, no network, timeouts) must
      // NOT log the user out.
      final status = e.response?.statusCode;
      if (status == 401 || status == 403) {
        await _storage.deleteAll();
      }
      return const AuthState();
    } catch (_) {
      // Unexpected (non-network) error: keep tokens, just start logged out.
      return const AuthState();
    }
  }

  Future<void> login({required String identifier, required String password}) async {
    final UserModel user;
    try {
      final res = await _api.post(
        ApiConstants.login,
        data: {'identifier': identifier, 'password': password},
      );
      await _storage.write(key: StorageKeys.authToken, value: res.data['access_token']);
      await _storage.write(key: StorageKeys.refreshToken, value: res.data['refresh_token']);
      user = UserModel.fromJson(res.data['user']);
    } catch (e) {
      state = AsyncData(AuthState(error: _parseError(e)));
      return;
    }

    state = AsyncData(AuthState(
      isLoggedIn: true,
      isOnboarded: user.isOnboarded,
      user: user,
    ));

    try {
      _invalidateUserData();
    } catch (e) {
      log.err('Failed to invalidate user data after login: $e');
    }
  }

  Future<void> register({
    required String fullName,
    required String username,
    required String email,
    required String password,
    required String otp,
  }) async {
    final UserModel user;
    try {
      final res = await _api.post(
        ApiConstants.register,
        data: {
          'full_name': fullName,
          'username': username,
          'email': email,
          'password': password,
          'otp': otp,
        },
      );
      await _storage.write(key: StorageKeys.authToken, value: res.data['access_token']);
      await _storage.write(key: StorageKeys.refreshToken, value: res.data['refresh_token']);
      user = UserModel.fromJson(res.data['user']);
    } catch (e) {
      state = AsyncData(AuthState(error: _parseError(e)));
      return;
    }

    state = AsyncData(AuthState(
      isLoggedIn: true,
      isOnboarded: false,
      user: user,
    ));

    try {
      _invalidateUserData();
    } catch (e) {
      log.err('Failed to invalidate user data after register: $e');
    }
  }

  Future<void> forgotPassword(String email) async {
    await _api.post('/api/auth/forgot-password', data: {'email': email});
  }

  /// Check if username or email already exists before proceeding
  Future<void> checkAvailability(String username, String email) async {
    try {
      await _api.post('/api/auth/check-availability', data: {
        'username': username,
        'email': email,
      });
    } catch (e) {
      throw _parseError(e);
    }
  }

  /// Send an OTP to the user's email for registration verification
  Future<void> sendRegistrationOtp(String email) async {
    try {
      await _api.post('/api/auth/send-registration-otp', data: {
        'email': email,
      });
    } catch (e) {
      throw _parseError(e);
    }
  }

  /// Verify the OTP code emailed to the user. Returns true if valid.
  Future<bool> verifyOtp(String email, String code) async {
    final res = await _api.post('/api/auth/verify-otp', data: {
      'email': email,
      'code': code,
    });
    return res.data['ok'] == true;
  }

  /// Set a new password after OTP verification (forgot-password flow).
  Future<void> resetPassword(String email, String code, String newPassword) async {
    await _api.post('/api/auth/reset-password', data: {
      'email': email,
      'code': code,
      'new_password': newPassword,
    });
  }

  /// Change the logged-in user's password via OTP sent to their own email.
  Future<void> changePassword(String email, String code, String newPassword) async {
    await _api.post('/api/auth/change-password', data: {
      'email': email,
      'code': code,
      'new_password': newPassword,
    });
  }

  Future<void> updatePreferences(Map<String, dynamic> prefs) async {
    final res = await _api.patch(ApiConstants.userProfile, data: prefs);
    final user = UserModel.fromJson(res.data);
    state = AsyncData(AuthState(
      isLoggedIn: true,
      isOnboarded: user.isOnboarded,
      user: user,
    ));
  }

  Future<void> logout() async {
    await _storage.deleteAll();
    state = const AsyncData(AuthState());
    try {
      _invalidateUserData();
    } catch (e) {
      log.err('Failed to invalidate user data on logout: $e');
    }
  }

  Future<void> deleteAccount() async {
    try {
      await _api.delete('/api/auth/account');
    } catch (e) {
      log.err('Failed to delete account on backend: $e');
      throw _parseError(e);
    }
    await _storage.deleteAll();
    state = const AsyncData(AuthState());
    try {
      _invalidateUserData();
    } catch (e) {
      log.err('Failed to invalidate user data on deleteAccount: $e');
    }
  }

  void _invalidateUserData() {
    // Note: conversationsProvider and messagesProvider already watch
    // currentUserProvider (which watches authStateProvider). When authStateProvider
    // updates, Riverpod automatically rebuilds them. Calling ref.invalidate()
    // on a downstream provider from an upstream provider triggers a Riverpod
    // CircularDependencyError.
    ref.invalidate(currentConversationIdProvider);
    ref.invalidate(expensesProvider);
    ref.invalidate(expenseSummaryProvider);
    ref.invalidate(expenseAnalyticsProvider);
    ref.invalidate(medicationsProvider);
    ref.invalidate(adherenceProvider);
    ref.invalidate(inventoryProvider);
    ref.invalidate(unifiedTimelineProvider);
    ref.invalidate(memoryProvider);
    ref.invalidate(newsProvider);
    ref.invalidate(remindersProvider);
    ref.invalidate(tasksProvider);
  }

  String _parseError(dynamic e) {
    log.err('Auth error: $e');
    if (e is DioException) {
      final status = e.response?.statusCode;
      String? detail;
      final data = e.response?.data;
      if (data is Map) detail = data['detail'] as String?;

      switch (status) {
        case 400:
          return detail ?? 'Invalid credentials';
        case 401:
          return 'Incorrect email/username or password';
        case 404:
          return 'User not found';
        case 409:
          return detail ?? 'Username or email already exists';
      }

      // Connection-level failures (server not running / unreachable)
      if (e.type == DioExceptionType.connectionError ||
          e.type == DioExceptionType.connectionTimeout ||
          e.type == DioExceptionType.receiveTimeout ||
          e.type == DioExceptionType.sendTimeout) {
        return 'Cannot reach the server. Make sure the backend is running and reconnect.';
      }

      return detail ?? 'Something went wrong. Please try again.';
    }
    if (e is Exception) {
      final str = e.toString();
      if (str.contains('400')) return 'Invalid credentials';
      if (str.contains('409')) return 'Username or email already exists';
      if (str.contains('404')) return 'User not found';
    }
    return 'Something went wrong. Please try again.';
  }
}
