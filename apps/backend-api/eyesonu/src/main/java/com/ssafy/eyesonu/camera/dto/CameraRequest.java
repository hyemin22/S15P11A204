package com.ssafy.eyesonu.camera.dto;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.DecimalMax;
import jakarta.validation.constraints.DecimalMin;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

public record CameraRequest(
        @Schema(description = "카메라 이름", example = "Zone A 복도")
        @NotBlank String cameraName,
        @Schema(description = "Raspberry Pi 식별자", example = "RPI-ZONE-A-01")
        @NotBlank String raspberryId,
        @Schema(description = "위도", example = "37.5015")
        @NotNull @DecimalMin("-90.0") @DecimalMax("90.0") Double latitude,
        @Schema(description = "경도", example = "127.0402")
        @NotNull @DecimalMin("-180.0") @DecimalMax("180.0") Double longitude,
        @Schema(description = "설치 주소", example = "서울특별시 강남구")
        @NotBlank String address,
        @Schema(description = "RTSP 스트리밍 URL", example = "rtsp://camera.internal/live",
                accessMode = Schema.AccessMode.WRITE_ONLY)
        @NotBlank String rtspUrl) {
}
