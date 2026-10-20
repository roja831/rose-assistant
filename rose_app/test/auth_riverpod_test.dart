import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:rose_app/core/constants/app_constants.dart';
import 'package:rose_app/core/storage/secure_storage.dart';
import 'package:rose_app/features/auth/providers/auth_provider.dart';
import 'package:rose_app/features/auth/models/user_model.dart';
import 'package:rose_app/features/chat/providers/chat_provider.dart';
import 'package:rose_app/features/expenses/screens/expenses_screen.dart';
import 'package:rose_app/features/medications/screens/medications_screen.dart';
import 'package:rose_app/features/inventory/screens/inventory_screen.dart';
import 'package:rose_app/features/timeline/screens/timeline_screen.dart';
import 'package:rose_app/features/memory/screens/memory_screen.dart';
import 'package:rose_app/features/news/screens/news_screen.dart';
import 'package:rose_app/features/reminders/screens/reminders_screen.dart';
import 'package:rose_app/features/tasks/screens/tasks_screen.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    SharedPreferences.setMockInitialValues({});
  });

  test('All user data providers remain stable across login and logout without circular dependencies', () async {
    final container = ProviderContainer();
    addTearDown(container.dispose);

    // 1. Mount listeners for ALL user-specific providers
    container.listen(conversationsProvider, (_, __) {});
    container.listen(messagesProvider('test-conv'), (_, __) {});
    container.listen(currentConversationIdProvider, (_, __) {});
    container.listen(expensesProvider, (_, __) {});
    container.listen(expenseSummaryProvider, (_, __) {});
    container.listen(expenseAnalyticsProvider, (_, __) {});
    container.listen(medicationsProvider, (_, __) {});
    container.listen(adherenceProvider, (_, __) {});
    container.listen(inventoryProvider, (_, __) {});
    container.listen(unifiedTimelineProvider(DateTime(2026, 10, 20)), (_, __) {});
    container.listen(memoryProvider, (_, __) {});
    container.listen(newsProvider(const NewsRequest('general', 'en')), (_, __) {});
    container.listen(remindersProvider('all'), (_, __) {});
    container.listen(tasksProvider, (_, __) {});

    // Write a mock token to verify credentials clearing
    final storage = AppSecureStorage.instance;
    await storage.write(key: StorageKeys.authToken, value: 'mock-token-xyz');
    expect(await storage.read(key: StorageKeys.authToken), equals('mock-token-xyz'));

    // 2. Perform logout (clears credentials, sets auth state, invalidates user data)
    await container.read(authStateProvider.notifier).logout();

    // Verify storage wiped
    expect(await storage.read(key: StorageKeys.authToken), isNull);
    expect(container.read(currentUserProvider), isNull);
    expect(container.read(authStateProvider).value?.isLoggedIn, isFalse);

    // Verify conversationsProvider returns empty list when logged out
    final convs = await container.read(conversationsProvider.future);
    expect(convs, isEmpty);

    // 3. Simulate successful login state transition
    const testUser = UserModel(
      id: 'test-user-id',
      username: 'testuser',
      fullName: 'Test User',
      email: 'test@example.com',
      isOnboarded: true,
    );

    await storage.write(key: StorageKeys.authToken, value: 'new-valid-token');

    container.read(authStateProvider.notifier).state = const AsyncData(AuthState(
      isLoggedIn: true,
      isOnboarded: true,
      user: testUser,
    ));

    expect(container.read(currentUserProvider)?.id, equals('test-user-id'));
    expect(container.read(authStateProvider).value?.isLoggedIn, isTrue);

    // 4. Perform logout now that user was logged in and all providers have listeners
    await container.read(authStateProvider.notifier).logout();

    expect(await storage.read(key: StorageKeys.authToken), isNull);
    expect(container.read(currentUserProvider), isNull);
    expect(container.read(authStateProvider).value?.isLoggedIn, isFalse);
  });
}
