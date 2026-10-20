import 'package:geolocator/geolocator.dart';
import 'package:geocoding/geocoding.dart';
import 'package:flutter/foundation.dart';

class ProactiveLocationService {
  static final ProactiveLocationService instance = ProactiveLocationService._();
  ProactiveLocationService._();

  Future<LocationData?> getCurrentLocation() async {
    try {
      bool serviceEnabled = await Geolocator.isLocationServiceEnabled();
      if (!serviceEnabled) {
        debugPrint('[ProactiveLocation] Location services disabled');
        return null;
      }

      LocationPermission permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied) {
        permission = await Geolocator.requestPermission();
        if (permission == LocationPermission.denied) {
          debugPrint('[ProactiveLocation] Location permission denied');
          return null;
        }
      }

      if (permission == LocationPermission.deniedForever) {
        debugPrint('[ProactiveLocation] Location permission permanently denied');
        return null;
      }

      Position position = await Geolocator.getCurrentPosition(
        desiredAccuracy: LocationAccuracy.high,
        timeLimit: const Duration(seconds: 10),
      );

      String? address = await _getAddressFromCoordinates(
        position.latitude,
        position.longitude,
      );

      return LocationData(
        latitude: position.latitude,
        longitude: position.longitude,
        address: address,
        accuracy: position.accuracy,
        altitude: position.altitude,
        timestamp: position.timestamp,
      );
    } catch (e) {
      debugPrint('[ProactiveLocation] Error getting location: $e');
      return null;
    }
  }

  Future<String?> _getAddressFromCoordinates(double lat, double lng) async {
    try {
      List<Placemark> placemarks = await placemarkFromCoordinates(lat, lng);
      if (placemarks.isNotEmpty) {
        final place = placemarks.first;
        final parts = [
          place.street,
          place.locality,
          place.administrativeArea,
          place.country,
        ].where((p) => p != null && p.isNotEmpty).toList();

        if (parts.isNotEmpty) {
          return parts.join(', ');
        }
      }
    } catch (e) {
      debugPrint('[ProactiveLocation] Geocoding error: $e');
    }
    return null;
  }

  String generateGoogleMapsLink(double latitude, double longitude) {
    return 'https://maps.google.com/?q=$latitude,$longitude';
  }

  String generateGoogleMapsDirectionsLink(
    double latitude,
    double longitude, {
    String? destination,
  }) {
    if (destination != null) {
      return 'https://www.google.com/maps/dir/?api=1&destination=$latitude,$longitude';
    }
    return generateGoogleMapsLink(latitude, longitude);
  }

  String generateLocationShareText(LocationData location, {String? message}) {
    final buffer = StringBuffer();
    if (message != null) {
      buffer.writeln(message);
      buffer.writeln();
    }
    buffer.writeln('My Location:');
    if (location.address != null) {
      buffer.writeln(location.address);
    }
    buffer.writeln(location.toGoogleMapsLink());
    return buffer.toString();
  }

  Future<LocationData?> getLastKnownLocation() async {
    try {
      final position = await Geolocator.getLastKnownPosition();
      if (position != null) {
        String? address = await _getAddressFromCoordinates(
          position.latitude,
          position.longitude,
        );
        return LocationData(
          latitude: position.latitude,
          longitude: position.longitude,
          address: address,
          accuracy: position.accuracy,
          altitude: position.altitude,
          timestamp: position.timestamp,
        );
      }
    } catch (e) {
      debugPrint('[ProactiveLocation] Error getting last known location: $e');
    }
    return null;
  }

  Stream<LocationData> getLocationStream({
    int distanceFilter = 10,
    Duration? interval = const Duration(seconds: 5),
  }) {
    return Geolocator.getPositionStream(
      locationSettings: LocationSettings(
        accuracy: LocationAccuracy.high,
        distanceFilter: distanceFilter,
      ),
    ).map((position) {
      return LocationData(
        latitude: position.latitude,
        longitude: position.longitude,
        accuracy: position.accuracy,
        altitude: position.altitude,
        timestamp: position.timestamp,
      );
    });
  }
}

class LocationData {
  final double latitude;
  final double longitude;
  final String? address;
  final double? accuracy;
  final double? altitude;
  final DateTime? timestamp;

  LocationData({
    required this.latitude,
    required this.longitude,
    this.address,
    this.accuracy,
    this.altitude,
    this.timestamp,
  });

  String toGoogleMapsLink() {
    return 'https://maps.google.com/?q=$latitude,$longitude';
  }

  String toShortLink() {
    return 'https://maps.google.com/?q=$latitude,$longitude';
  }

  Map<String, dynamic> toJson() {
    return {
      'latitude': latitude,
      'longitude': longitude,
      'address': address,
      'accuracy': accuracy,
      'altitude': altitude,
      'timestamp': timestamp?.toIso8601String(),
    };
  }

  factory LocationData.fromJson(Map<String, dynamic> json) {
    return LocationData(
      latitude: json['latitude'] as double,
      longitude: json['longitude'] as double,
      address: json['address'] as String?,
      accuracy: json['accuracy'] as double?,
      altitude: json['altitude'] as double?,
      timestamp: json['timestamp'] != null
          ? DateTime.parse(json['timestamp'] as String)
          : null,
    );
  }
}
