package com.ssafy.eyesonu.camera.dto;

import java.time.Instant;
import java.util.List;

public record CameraResponse(long id, String cameraName, String raspberryId,
                             Double latitude, Double longitude, String address, String status) {

    public record Single(Instant timestamp, CameraResponse data) {
    }

    public record ListResponse(Instant timestamp, List<CameraResponse> data) {
    }
}
