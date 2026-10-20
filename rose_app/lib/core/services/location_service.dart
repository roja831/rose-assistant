import 'package:geolocator/geolocator.dart';
import 'package:geocoding/geocoding.dart';

class UserCoordinates {
  final double latitude;
  final double longitude;
  final String? locality;
  final String? address;

  const UserCoordinates({
    required this.latitude,
    required this.longitude,
    this.locality,
    this.address,
  });
}

class LocationService {
  static Future<UserCoordinates?> getCoordinates() async {
    try {
      bool serviceEnabled = await Geolocator.isLocationServiceEnabled();
      if (!serviceEnabled) return null;

      LocationPermission permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied) {
        permission = await Geolocator.requestPermission();
        if (permission == LocationPermission.denied) return null;
      }
      
      if (permission == LocationPermission.deniedForever) return null;

      // Try fast cached position first
      Position? position = await Geolocator.getLastKnownPosition();

      // If no cached position, get current with 4 second timeout
      position ??= await Geolocator.getCurrentPosition(
        desiredAccuracy: LocationAccuracy.medium,
        timeLimit: const Duration(seconds: 4),
      );

      String? locality;
      String? fullAddress;
      try {
        final placemarks = await placemarkFromCoordinates(
          position.latitude,
          position.longitude,
        );

        if (placemarks.isNotEmpty) {
          final place = placemarks.first;
          locality = place.locality ?? place.subAdministrativeArea ?? place.name;
          final parts = [
            place.locality ?? place.name, 
            place.administrativeArea, 
            place.country
          ].where((p) => p != null && p.isNotEmpty).toList();
          
          if (parts.isNotEmpty) fullAddress = parts.join(', ');
        }
      } catch (_) {}

      return UserCoordinates(
        latitude: position.latitude,
        longitude: position.longitude,
        locality: locality,
        address: fullAddress,
      );
    } catch (_) {
      return null;
    }
  }

  static Future<String?> getCurrentLocation() async {
    final coords = await getCoordinates();
    return coords?.address ?? coords?.locality;
  }
}
