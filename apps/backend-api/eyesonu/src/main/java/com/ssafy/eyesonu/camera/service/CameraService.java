package com.ssafy.eyesonu.camera.service;

import com.ssafy.eyesonu.camera.dto.CameraRequest;
import com.ssafy.eyesonu.camera.dto.CameraResponse;
import org.springframework.stereotype.Service;

import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;

@Service
public class CameraService {

    /* TODO: Replace this temporary store with CameraMapper after the schema is finalized. */
    private final AtomicLong sequence = new AtomicLong();
    private final ConcurrentHashMap<Long, CameraResponse> cameras = new ConcurrentHashMap<>();

    public CameraResponse create(CameraRequest request) {
        long id = sequence.incrementAndGet();
        CameraResponse camera = new CameraResponse(id, request.cameraName(),
                request.raspberryId(), request.latitude(), request.longitude(), request.address(), "OFFLINE");
        cameras.put(id, camera);
        return camera;
    }

    public List<CameraResponse> findAll(String status, String search) {
        String normalizedStatus = status == null ? null : status.trim().toUpperCase(Locale.ROOT);
        String normalizedSearch = search == null ? null : search.trim().toLowerCase(Locale.ROOT);
        List<CameraResponse> filtered = cameras.values().stream()
                .filter(camera -> normalizedStatus == null || normalizedStatus.equals(camera.status()))
                .filter(camera -> normalizedSearch == null || normalizedSearch.isBlank()
                        || camera.cameraName().toLowerCase(Locale.ROOT).contains(normalizedSearch)
                        || camera.raspberryId().toLowerCase(Locale.ROOT).contains(normalizedSearch))
                .sorted(Comparator.comparing(CameraResponse::id).reversed())
                .toList();
        return filtered;
    }
}
