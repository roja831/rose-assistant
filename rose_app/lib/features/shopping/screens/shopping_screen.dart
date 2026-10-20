import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../../shared/widgets/glass_widgets.dart';
import '../../../shared/widgets/module_scaffold.dart';
import '../../../core/theme/app_theme.dart';
import '../../../core/network/api_service.dart';
import '../../../core/constants/app_constants.dart';

/// One product listing on one store, exactly as `GET /api/shopping/search`
/// returns it. Every store is normalized into this shape on the backend, so the
/// page never needs to know whether an offer came from Amazon or Flipkart.
class ShopOffer {
  final String productId;
  final String title;
  final String imageUrl;
  final double? price;
  final String currency;
  final double? rating;
  final int? reviewCount;
  final String store;
  final String storeKey;
  final String productUrl;
  final String availability;
  final double recommendationScore;
  final Map<String, dynamic> identity;

  const ShopOffer({
    required this.productId,
    required this.title,
    required this.imageUrl,
    required this.price,
    required this.currency,
    required this.rating,
    required this.reviewCount,
    required this.store,
    required this.storeKey,
    required this.productUrl,
    required this.availability,
    required this.recommendationScore,
    required this.identity,
  });

  bool get hasPrice => price != null && price! > 0;
  bool get hasRating => rating != null && rating! > 0;
  bool get isOutOfStock => availability == 'out_of_stock';

  /// `₹2,299` / `₹389.50`
  String get priceLabel {
    if (!hasPrice) return '';
    final symbol = currency == 'INR' ? '₹' : '$currency ';
    final value = price!;
    if (value == value.roundToDouble()) {
      return '$symbol${_thousands(value.round())}';
    }
    return '$symbol${value.toStringAsFixed(2)}';
  }

  static String _thousands(int value) {
    final text = value.toString();
    if (text.length <= 3) return text;
    final head = text.substring(0, text.length - 3);
    final tail = text.substring(text.length - 3);
    return '${_thousands(int.parse(head))},$tail';
  }

  factory ShopOffer.fromJson(Map<String, dynamic> j) {
    double? asDouble(dynamic v) {
      if (v == null) return null;
      if (v is num) return v.toDouble();
      return double.tryParse(v.toString());
    }

    int? asInt(dynamic v) {
      if (v == null) return null;
      if (v is num) return v.round();
      return int.tryParse(v.toString());
    }

    return ShopOffer(
      productId: (j['product_id'] ?? j['id'] ?? '').toString(),
      title: (j['title'] ?? j['name'] ?? '').toString(),
      imageUrl: (j['image_url'] ?? '').toString(),
      price: asDouble(j['price'] ?? j['price_value']),
      currency: (j['currency'] ?? 'INR').toString(),
      rating: asDouble(j['rating']),
      reviewCount: asInt(j['review_count']),
      store: (j['store'] ?? '').toString(),
      storeKey: (j['store_key'] ?? '').toString(),
      productUrl: (j['product_url'] ?? j['url'] ?? '').toString(),
      availability: (j['availability'] ?? 'unknown').toString(),
      recommendationScore: asDouble(j['recommendation_score']) ?? 0,
      identity: (j['identity'] as Map?)?.cast<String, dynamic>() ?? const {},
    );
  }
}

/// The same product offered by several stores - the "BEST PRICE FOUND" panel.
class ShopComparison {
  final String title;
  final int storeCount;
  final double priceSpread;
  final List<ShopOffer> offers;
  final ShopOffer? cheapest;
  final ShopOffer? bestRated;
  final ShopOffer? mostReviewed;

  const ShopComparison({
    required this.title,
    required this.storeCount,
    required this.priceSpread,
    required this.offers,
    required this.cheapest,
    required this.bestRated,
    required this.mostReviewed,
  });

  factory ShopComparison.fromJson(Map<String, dynamic> j) {
    ShopOffer? one(dynamic v) =>
        v is Map ? ShopOffer.fromJson(v.cast<String, dynamic>()) : null;
    return ShopComparison(
      title: (j['title'] ?? 'Same product').toString(),
      storeCount: (j['store_count'] as num?)?.toInt() ?? 0,
      priceSpread: (j['price_spread'] as num?)?.toDouble() ?? 0,
      offers: ((j['offers'] as List?) ?? const [])
          .whereType<Map>()
          .map((e) => ShopOffer.fromJson(e.cast<String, dynamic>()))
          .toList(),
      cheapest: one(j['cheapest']),
      bestRated: one(j['best_rated']),
      mostReviewed: one(j['most_reviewed']),
    );
  }
}

/// The whole response, including the metadata the filter bar renders from.
class ShopResult {
  final String query;
  final int totalFound;
  final String sortLabel;
  final bool usedWebFallback;
  final List<String> storesSearched;
  final List<ShopOffer> offers;
  final List<ShopComparison> comparisons;

  const ShopResult({
    required this.query,
    required this.totalFound,
    required this.sortLabel,
    required this.usedWebFallback,
    required this.storesSearched,
    required this.offers,
    required this.comparisons,
  });

  static const empty = ShopResult(
    query: '', totalFound: 0, sortLabel: '', usedWebFallback: false,
    storesSearched: [], offers: [], comparisons: [],
  );

  factory ShopResult.fromJson(Map<String, dynamic> j) => ShopResult(
        query: (j['query'] ?? '').toString(),
        totalFound: (j['total_found'] as num?)?.toInt() ?? 0,
        sortLabel: (j['sort_label'] ?? '').toString(),
        usedWebFallback: j['used_web_fallback'] == true,
        storesSearched: ((j['stores_searched'] as List?) ?? const [])
            .map((e) => e.toString())
            .toList(),
        offers: ((j['results'] as List?) ?? const [])
            .whereType<Map>()
            .map((e) => ShopOffer.fromJson(e.cast<String, dynamic>()))
            .toList(),
        comparisons: ((j['comparisons'] as List?) ?? const [])
            .whereType<Map>()
            .map((e) => ShopComparison.fromJson(e.cast<String, dynamic>()))
            .toList(),
      );
}

/// Sort keys, mirroring `shopping/ranking.py` on the backend. The names match
/// the server's `sort` values (`price_low`, `price_high`, `rating`, ...) so a
/// future screen can pass them straight through in the query string.
enum ShopSort { recommended, priceLow, priceHigh, rating, reviews }

extension on ShopSort {
  String get label => switch (this) {
        ShopSort.recommended => 'Recommended',
        ShopSort.priceLow => 'Price: Low → High',
        ShopSort.priceHigh => 'Price: High → Low',
        ShopSort.rating => 'Rating: High → Low',
        ShopSort.reviews => 'Most Reviewed',
      };

  IconData get icon => switch (this) {
        ShopSort.recommended => Icons.auto_awesome_rounded,
        ShopSort.priceLow => Icons.arrow_upward_rounded,
        ShopSort.priceHigh => Icons.arrow_downward_rounded,
        ShopSort.rating => Icons.star_rounded,
        ShopSort.reviews => Icons.groups_rounded,
      };
}

class ShoppingScreen extends StatefulWidget {
  const ShoppingScreen({super.key});

  @override
  State<ShoppingScreen> createState() => _ShoppingScreenState();
}

class _ShoppingScreenState extends State<ShoppingScreen> {
  final _searchCtrl = TextEditingController();

  ShopResult _result = ShopResult.empty;
  bool _isLoading = false;
  String? _error;

  ShopSort _sort = ShopSort.recommended;

  /// Empty means every store. Multi-select, because comparing two stores is the
  /// whole point of the page.
  final Set<String> _selectedStores = {};

  double? _minRating;
  double? _maxPrice;
  bool _inStockOnly = false;

  // ── Data ────────────────────────────────────────────────────────────────
  Future<void> _search() async {
    final query = _searchCtrl.text.trim();
    if (query.isEmpty || _isLoading) return;

    _clearFilters();

    setState(() {
      _isLoading = true;
      _error = null;
    });

    try {
      final requestId = DateTime.now().millisecondsSinceEpoch.toString();
      debugPrint('[SHOPPING][REQUEST] request_id=$requestId query="$query"');

      // Only `q` is sent: the backend supports server-side sort/filter too, but
      // the whole result set already arrived, so sorting and filtering locally
      // keeps every chip tap instant instead of a round trip.
      final res = await ApiService.instance.get(
        ApiConstants.shoppingSearch,
        queryParams: {'q': query, 'limit': 60, 'request_id': requestId},
      );
      final parsed = ShopResult.fromJson(
        (res.data as Map).cast<String, dynamic>(),
      );
      if (!mounted) return;
      setState(() {
        _result = parsed;
        _isLoading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _isLoading = false;
        _error = 'Could not reach the shopping service.';
        _result = ShopResult.empty;
      });
    }
  }

  /// Store keys present in the current results, in registry order when known.
  List<String> get _availableStoreKeys {
    final seen = <String>{};
    for (final offer in _result.offers) {
      if (offer.storeKey.isNotEmpty) seen.add(offer.storeKey);
    }
    // Keep the backend's registry order so the chips do not jump around.
    final ordered = _result.storesSearched.where(seen.contains).toList();
    for (final key in seen) {
      if (!ordered.contains(key)) ordered.add(key);
    }
    return ordered;
  }

  String _storeLabel(String key) {
    for (final offer in _result.offers) {
      if (offer.storeKey == key && offer.store.isNotEmpty) return offer.store;
    }
    return key;
  }

  /// Apply the filter bar, then sort. A row is only dropped when it genuinely
  /// contradicts a filter - an offer whose store published no price is not
  /// "over budget", it is simply unknown.
  List<ShopOffer> get _visibleOffers {
    var rows = _result.offers.where((o) {
      if (_selectedStores.isNotEmpty && !_selectedStores.contains(o.storeKey)) {
        return false;
      }
      if (_minRating != null && o.hasRating && o.rating! < _minRating!) {
        return false;
      }
      if (_maxPrice != null && o.hasPrice && o.price! > _maxPrice!) return false;
      if (_inStockOnly && o.isOutOfStock) return false;
      return true;
    }).toList();

    switch (_sort) {
      case ShopSort.recommended:
        rows.sort((a, b) =>
            b.recommendationScore.compareTo(a.recommendationScore));
      case ShopSort.priceLow:
        rows.sort((a, b) => _byPrice(a, b, ascending: true));
      case ShopSort.priceHigh:
        rows.sort((a, b) => _byPrice(a, b, ascending: false));
      case ShopSort.rating:
        rows.sort((a, b) => _byNullable(b.rating, a.rating));
      case ShopSort.reviews:
        rows.sort((a, b) => _byNullable(b.reviewCount, a.reviewCount));
    }
    return rows;
  }

  static int _byPrice(ShopOffer a, ShopOffer b, {required bool ascending}) {
    if (!a.hasPrice && !b.hasPrice) return 0;
    if (!a.hasPrice) return 1;   // unknown price always sorts last
    if (!b.hasPrice) return -1;
    return ascending
        ? a.price!.compareTo(b.price!)
        : b.price!.compareTo(a.price!);
  }

  static int _byNullable(num? a, num? b) {
    if (a == null && b == null) return 0;
    if (a == null) return 1;
    if (b == null) return -1;
    return a.compareTo(b);
  }

  bool get _filtersDirty =>
      _selectedStores.isNotEmpty ||
      _minRating != null ||
      _maxPrice != null ||
      _inStockOnly;

  void _clearFilters() {
    setState(() {
      _selectedStores.clear();
      _minRating = null;
      _maxPrice = null;
      _inStockOnly = false;
    });
  }

  // ── UI ──────────────────────────────────────────────────────────────────
  @override
  Widget build(BuildContext context) {
    final offers = _visibleOffers;

    return ModuleScaffold(
      title: 'Shopping',
      icon: Icons.shopping_bag_rounded,
      accentColor: const Color(0xFF9B7FE8),
      children: [
        // ── Search bar ────────────────────────────────────────────────────
        GlassCard(
          padding: const EdgeInsets.all(12),
          child: Row(children: [
            Expanded(
              child: TextField(
                controller: _searchCtrl,
                textInputAction: TextInputAction.search,
                decoration: const InputDecoration(
                  hintText: 'Search products…',
                  prefixIcon: Icon(Icons.search_rounded),
                  border: InputBorder.none,
                  enabledBorder: InputBorder.none,
                  focusedBorder: InputBorder.none,
                  filled: false,
                ),
                onSubmitted: (_) => _search(),
              ),
            ),
            Container(
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(12),
                gradient: AppColors.primaryGradient,
              ),
              child: IconButton(
                onPressed: _isLoading ? null : _search,
                icon: _isLoading
                    ? const SizedBox(
                        width: 18, height: 18,
                        child: CircularProgressIndicator(
                          strokeWidth: 2, color: Colors.white),
                      )
                    : const Icon(Icons.search_rounded, color: Colors.white),
              ),
            ),
          ]),
        ),
        const SizedBox(height: 12),

        if (_error != null) ...[
          _Notice(text: _error!, icon: Icons.cloud_off_rounded),
          const SizedBox(height: 12),
        ],

        // ── Result count ──────────────────────────────────────────────────
        if (offers.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Text(
              '${offers.length} result${offers.length == 1 ? '' : 's'}'
              ' • ${_sort.label}',
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ),

        // ── Sort chips ────────────────────────────────────────────────────
        if (_result.offers.isNotEmpty) ...[
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(children: [
              for (final sort in ShopSort.values) ...[
                _SortChip(
                  sort: sort,
                  selected: _sort == sort,
                  onTap: () => setState(() => _sort = sort),
                ),
                const SizedBox(width: 8),
              ],
            ]),
          ),
          const SizedBox(height: 8),

          // ── Store filter chips (multi-select) ───────────────────────────
          if (_availableStoreKeys.length > 1)
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(children: [
                _StoreChip(
                  label: 'All Stores',
                  selected: _selectedStores.isEmpty,
                  onTap: () => setState(_selectedStores.clear),
                ),
                for (final key in _availableStoreKeys)
                  Padding(
                    padding: const EdgeInsets.only(left: 6),
                    child: _StoreChip(
                      label: _storeLabel(key),
                      selected: _selectedStores.contains(key),
                      onTap: () => setState(() {
                        if (!_selectedStores.remove(key)) {
                          _selectedStores.add(key);
                        }
                      }),
                    ),
                  ),
              ]),
            ),
          const SizedBox(height: 8),

          // ── Rating / price / stock filters ──────────────────────────────
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(children: [
              _ToggleChip(
                label: '★ 4+',
                selected: _minRating == 4,
                onTap: () =>
                    setState(() => _minRating = _minRating == 4 ? null : 4),
              ),
              const SizedBox(width: 6),
              _ToggleChip(
                label: '★ 3+',
                selected: _minRating == 3,
                onTap: () =>
                    setState(() => _minRating = _minRating == 3 ? null : 3),
              ),
              const SizedBox(width: 6),
              _ToggleChip(
                label: 'In Stock',
                icon: Icons.check_circle_outline_rounded,
                selected: _inStockOnly,
                onTap: () => setState(() => _inStockOnly = !_inStockOnly),
              ),
              const SizedBox(width: 6),
              for (final cap in const [500.0, 1000.0, 2000.0, 5000.0]) ...[
                _ToggleChip(
                  label: '≤ ₹${cap.toInt()}',
                  selected: _maxPrice == cap,
                  onTap: () =>
                      setState(() => _maxPrice = _maxPrice == cap ? null : cap),
                ),
                const SizedBox(width: 6),
              ],
              if (_filtersDirty)
                _ToggleChip(
                  label: 'Clear',
                  icon: Icons.close_rounded,
                  selected: false,
                  onTap: _clearFilters,
                ),
            ]),
          ),
          const SizedBox(height: 12),
        ],

        // ── BEST PRICE FOUND ──────────────────────────────────────────────
        if (_selectedStores.isEmpty)
          for (final comparison in _result.comparisons.take(2)) ...[
            _ComparisonCard(comparison: comparison),
            const SizedBox(height: 12),
          ],

        // ── Product cards ─────────────────────────────────────────────────
        for (final offer in offers)
          _OfferCard(offer: offer, headers: _headersFor),

        // ── Empty / first-run states ──────────────────────────────────────
        if (!_isLoading && offers.isEmpty) ...[
          const SizedBox(height: 8),
          _EmptyState(
            searched: _result.query.isNotEmpty,
            narrowed: _filtersDirty && _result.offers.isNotEmpty,
            usedFallback: _result.usedWebFallback,
            onClear: _clearFilters,
          ),
        ],
      ],
    );
  }

  /// Retail CDNs refuse hot-linked images unless a Referer from their own site
  /// is present, which is why every card used to fall back to a placeholder.
  Map<String, String> _headersFor(String imageUrl, String? pageUrl) {
    final headers = <String, String>{};
    if (imageUrl.contains('myntra') || imageUrl.contains('myntassets')) {
      headers['Referer'] = 'https://www.myntra.com/';
    } else if (imageUrl.contains('amazon') || imageUrl.contains('media-amazon')) {
      headers['Referer'] = 'https://www.amazon.in/';
    } else if (imageUrl.contains('flipkart') || imageUrl.contains('flixcart') ||
        imageUrl.contains('rukminim')) {
      headers['Referer'] = 'https://www.flipkart.com/';
    } else if (imageUrl.contains('ajio') || imageUrl.contains('rilcom')) {
      headers['Referer'] = 'https://www.ajio.com/';
    } else if (imageUrl.contains('croma')) {
      headers['Referer'] = 'https://www.croma.com/';
    } else if (imageUrl.contains('meesho')) {
      headers['Referer'] = 'https://www.meesho.com/';
    } else if (imageUrl.contains('nykaa')) {
      headers['Referer'] = 'https://www.nykaafashion.com/';
    } else if (imageUrl.contains('tatacliq')) {
      headers['Referer'] = 'https://www.tatacliq.com/';
    } else if (pageUrl != null && pageUrl.isNotEmpty) {
      try {
        final uri = Uri.parse(pageUrl);
        headers['Referer'] = '${uri.scheme}://${uri.host}/';
      } catch (_) {}
    }
    return headers;
  }
}

/// A single product card, matching the layout ROSE shows on the Shopping page:
/// image, title, star rating with review count, price, store, [View & Buy].
class _OfferCard extends StatelessWidget {
  final ShopOffer offer;
  final Map<String, String> Function(String imageUrl, String? pageUrl) headers;

  const _OfferCard({required this.offer, required this.headers});

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      margin: const EdgeInsets.only(bottom: 12),
      padding: EdgeInsets.zero,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        // ── Product image ──────────────────────────────────────────────
        if (offer.imageUrl.isNotEmpty)
          ClipRRect(
            borderRadius: const BorderRadius.vertical(top: Radius.circular(20)),
            child: Image.network(
              offer.imageUrl,
              height: 180,
              width: double.infinity,
              fit: BoxFit.cover,
              headers: headers(offer.imageUrl, offer.productUrl),
              errorBuilder: (_, __, ___) =>
                  _ImagePlaceholder(store: offer.store),
            ),
          )
        else
          _ImagePlaceholder(store: offer.store),

        Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // ── Store badge + stock state ────────────────────────────
              Row(children: [
                if (offer.store.isNotEmpty)
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 10, vertical: 3),
                    decoration: BoxDecoration(
                      color: AppColors.rosePurple.withValues(alpha: 0.15),
                      borderRadius: BorderRadius.circular(20),
                    ),
                    child: Text(
                      offer.store,
                      style: const TextStyle(
                        fontSize: 11,
                        color: AppColors.rosePurple,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                const Spacer(),
                if (offer.isOutOfStock)
                  const Text(
                    'Out of stock',
                    style: TextStyle(fontSize: 11, color: AppColors.warning),
                  ),
              ]),
              const SizedBox(height: 8),

              Text(
                offer.title,
                style: Theme.of(context)
                    .textTheme
                    .titleSmall
                    ?.copyWith(fontWeight: FontWeight.w600),
                maxLines: 3,
                overflow: TextOverflow.ellipsis,
              ),
              const SizedBox(height: 6),

              if (offer.hasRating)
                _StarRow(rating: offer.rating!, reviewCount: offer.reviewCount),

              const SizedBox(height: 6),

              if (offer.hasPrice)
                Text(
                  offer.priceLabel,
                  style: const TextStyle(
                    fontWeight: FontWeight.w800,
                    fontSize: 20,
                    color: AppColors.roseCyan,
                  ),
                )
              else
                const Text(
                  'Price not published by this store',
                  style: TextStyle(
                    fontSize: 12,
                    color: AppColors.darkTextTertiary,
                    fontStyle: FontStyle.italic,
                  ),
                ),

              const SizedBox(height: 12),
              GlassButton(
                label: 'View & Buy',
                icon: Icons.open_in_new_rounded,
                isOutlined: true,
                onPressed: () {
                  if (offer.productUrl.isEmpty) return;
                  launchUrl(
                    Uri.parse(offer.productUrl),
                    mode: LaunchMode.externalApplication,
                  );
                },
              ),
            ],
          ),
        ),
      ]),
    );
  }
}

/// "🔥 BEST PRICE FOUND" - the same product priced by each store, so the
/// difference is obvious at a glance.
class _ComparisonCard extends StatelessWidget {
  final ShopComparison comparison;

  const _ComparisonCard({required this.comparison});

  @override
  Widget build(BuildContext context) {
    final cheapest = comparison.cheapest;
    final bestRated = comparison.bestRated;

    return GlassCard(
      margin: const EdgeInsets.only(bottom: 4),
      padding: const EdgeInsets.all(16),
      borderColor: AppColors.roseCyan.withValues(alpha: 0.4),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          const Text('🔥', style: TextStyle(fontSize: 16)),
          const SizedBox(width: 6),
          const Text(
            'BEST PRICE FOUND',
            style: TextStyle(
              fontSize: 12,
              fontWeight: FontWeight.w800,
              letterSpacing: 0.6,
              color: AppColors.roseCyan,
            ),
          ),
          const Spacer(),
          if (comparison.priceSpread > 0)
            Text(
              'save ₹${comparison.priceSpread.toInt()}',
              style: const TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w700,
                color: AppColors.success,
              ),
            ),
        ]),
        const SizedBox(height: 8),
        Text(
          comparison.title,
          style: Theme.of(context)
              .textTheme
              .titleSmall
              ?.copyWith(fontWeight: FontWeight.w700),
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
        ),
        const SizedBox(height: 10),

        // One row per store, cheapest first - this is the "Flipkart ₹2,299 vs
        // Amazon ₹2,499" comparison the page exists to show.
        for (final row in comparison.offers)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 3),
            child: Row(children: [
              SizedBox(
                width: 110,
                child: Text(
                  row.store,
                  style: const TextStyle(fontSize: 13),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              Expanded(
                child: Text(
                  row.hasPrice ? row.priceLabel : '—',
                  style: TextStyle(
                    fontSize: 14,
                    fontWeight: FontWeight.w700,
                    color: row.productUrl == cheapest?.productUrl
                        ? AppColors.success
                        : AppColors.darkTextPrimary,
                  ),
                ),
              ),
              if (row.hasRating)
                Text(
                  '★ ${row.rating!.toStringAsFixed(1)}',
                  style: const TextStyle(
                    fontSize: 12,
                    color: AppColors.darkTextSecondary,
                  ),
                ),
            ]),
          ),

        if (cheapest != null || bestRated != null) ...[
          const Divider(height: 18),
          if (cheapest != null)
            Text(
              'Cheapest: ${cheapest.store} ${cheapest.priceLabel}',
              style: const TextStyle(fontSize: 12, color: AppColors.success),
            ),
          if (bestRated != null)
            Text(
              'Highest rated: ${bestRated.store} '
              '★${bestRated.rating?.toStringAsFixed(1) ?? '—'}',
              style: const TextStyle(fontSize: 12, color: AppColors.roseGold),
            ),
        ],
      ]),
    );
  }
}

/// "★ 4.4 (2.3K)" - rating plus a compact review count.
class _StarRow extends StatelessWidget {
  final double rating;
  final int? reviewCount;

  const _StarRow({required this.rating, this.reviewCount});

  /// 2,341 -> "2.3K"; 15667 -> "15.7K"; 1200000 -> "1.2M"
  static String compactCount(int count) {
    if (count < 1000) return '$count';
    if (count < 1000000) {
      final value = count / 1000;
      return '${value.toStringAsFixed(value < 10 ? 1 : 0)}K';
    }
    final value = count / 1000000;
    return '${value.toStringAsFixed(1)}M';
  }

  @override
  Widget build(BuildContext context) {
    return Row(children: [
      const Icon(Icons.star_rounded, size: 16, color: AppColors.roseAmber),
      const SizedBox(width: 3),
      Text(
        rating.toStringAsFixed(1),
        style: const TextStyle(
          fontSize: 13,
          fontWeight: FontWeight.w700,
          color: AppColors.darkTextPrimary,
        ),
      ),
      if (reviewCount != null && reviewCount! > 0) ...[
        const SizedBox(width: 4),
        Text(
          '(${compactCount(reviewCount!)})',
          style: const TextStyle(
            fontSize: 12,
            color: AppColors.darkTextSecondary,
          ),
        ),
      ],
    ]);
  }
}

class _SortChip extends StatelessWidget {
  final ShopSort sort;
  final bool selected;
  final VoidCallback onTap;

  const _SortChip({
    required this.sort,
    required this.selected,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 200),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(20),
          color: selected
              ? AppColors.rosePurple.withValues(alpha: 0.3)
              : Colors.white10,
          border: Border.all(
            color: selected ? AppColors.rosePurple : Colors.white12,
          ),
        ),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Icon(
            sort.icon,
            size: 14,
            color: selected ? AppColors.rosePurple : Colors.white54,
          ),
          const SizedBox(width: 6),
          Text(
            sort.label,
            style: TextStyle(
              fontSize: 12,
              fontWeight: selected ? FontWeight.w700 : FontWeight.normal,
              color: selected ? AppColors.rosePurple : Colors.white70,
            ),
          ),
        ]),
      ),
    );
  }
}

class _StoreChip extends StatelessWidget {
  final String label;
  final bool selected;
  final VoidCallback onTap;

  const _StoreChip({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 200),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(20),
          color: selected
              ? AppColors.roseCyan.withValues(alpha: 0.2)
              : Colors.white10,
          border: Border.all(
            color: selected ? AppColors.roseCyan : Colors.white12,
          ),
        ),
        child: Text(
          label,
          style: TextStyle(
            fontSize: 12,
            fontWeight: selected ? FontWeight.w700 : FontWeight.normal,
            color: selected ? AppColors.roseCyan : Colors.white70,
          ),
        ),
      ),
    );
  }
}

class _ToggleChip extends StatelessWidget {
  final String label;
  final IconData? icon;
  final bool selected;
  final VoidCallback onTap;

  const _ToggleChip({
    required this.label,
    this.icon,
    required this.selected,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 180),
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(16),
          color: selected ? AppColors.roseAmber.withValues(alpha: 0.22)
              : Colors.white10,
          border: Border.all(
            color: selected ? AppColors.roseAmber : Colors.white12,
          ),
        ),
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          if (icon != null) ...[
            Icon(icon, size: 13,
              color: selected ? AppColors.roseAmber : Colors.white54),
            const SizedBox(width: 4),
          ],
          Text(
            label,
            style: TextStyle(
              fontSize: 11,
              fontWeight: selected ? FontWeight.w700 : FontWeight.normal,
              color: selected ? AppColors.roseAmber : Colors.white70,
            ),
          ),
        ]),
      ),
    );
  }
}

class _ImagePlaceholder extends StatelessWidget {
  final String? store;
  const _ImagePlaceholder({this.store});

  @override
  Widget build(BuildContext context) {
    return Container(
      height: 120,
      width: double.infinity,
      decoration: BoxDecoration(
        color: AppColors.rosePurple.withValues(alpha: 0.08),
        borderRadius: const BorderRadius.vertical(top: Radius.circular(20)),
      ),
      child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
        const Icon(Icons.shopping_bag_rounded, size: 40,
          color: AppColors.rosePurple),
        if (store != null && store!.isNotEmpty) ...[
          const SizedBox(height: 4),
          Text(store!,
            style: const TextStyle(
              color: AppColors.darkTextSecondary, fontSize: 12)),
        ],
      ]),
    );
  }
}

class _Notice extends StatelessWidget {
  final String text;
  final IconData icon;

  const _Notice({required this.text, required this.icon});

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      padding: const EdgeInsets.all(14),
      child: Row(children: [
        Icon(icon, size: 18, color: AppColors.warning),
        const SizedBox(width: 10),
        Expanded(
          child: Text(text, style: Theme.of(context).textTheme.bodySmall),
        ),
      ]),
    );
  }
}

/// First-run guidance and "no matches" states. Each one says what to do next
/// rather than just reporting emptiness.
class _EmptyState extends StatelessWidget {
  final bool searched;
  final bool narrowed;
  final bool usedFallback;
  final VoidCallback onClear;

  const _EmptyState({
    required this.searched,
    required this.narrowed,
    required this.usedFallback,
    required this.onClear,
  });

  @override
  Widget build(BuildContext context) {
    if (!searched) {
      return GlassCard(
        padding: const EdgeInsets.all(24),
        child: Column(children: [
          const Icon(Icons.shopping_bag_rounded, size: 48,
            color: AppColors.rosePurple),
          const SizedBox(height: 12),
          Text('Compare prices across stores',
            style: Theme.of(context).textTheme.titleSmall, textAlign: TextAlign.center),
          const SizedBox(height: 6),
          Text(
            'Search for anything - "nike shoes", "washing powder" - and ROSE '
            'shows the photo, price and rating from Amazon, Flipkart, Myntra '
            'and more, side by side.',
            style: Theme.of(context).textTheme.bodySmall,
            textAlign: TextAlign.center,
          ),
        ]),
      );
    }

    if (narrowed) {
      return GlassCard(
        padding: const EdgeInsets.all(20),
        child: Column(children: [
          const Icon(Icons.filter_alt_off_rounded, size: 40,
            color: AppColors.darkTextSecondary),
          const SizedBox(height: 10),
          Text('No products match these filters',
            style: Theme.of(context).textTheme.titleSmall),
          const SizedBox(height: 10),
          GlassButton(
            label: 'Clear filters',
            icon: Icons.close_rounded,
            isOutlined: true,
            onPressed: onClear,
          ),
        ]),
      );
    }

    return GlassCard(
      padding: const EdgeInsets.all(20),
      child: Column(children: [
        const Icon(Icons.search_off_rounded, size: 40,
          color: AppColors.darkTextSecondary),
        const SizedBox(height: 10),
        Text('Nothing found for that search',
          style: Theme.of(context).textTheme.titleSmall),
        const SizedBox(height: 6),
        Text(
          usedFallback
            ? 'No store listed it, so these are general web results - the '
              'price and rating may be missing.'
            : 'Try a shorter, more ordinary product name.',
          style: Theme.of(context).textTheme.bodySmall,
          textAlign: TextAlign.center,
        ),
      ]),
    );
  }
}





