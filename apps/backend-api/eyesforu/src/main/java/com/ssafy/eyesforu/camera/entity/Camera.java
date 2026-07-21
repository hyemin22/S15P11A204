package com.ssafy.eyesforu.camera.entity;

import lombok.*;

import java.math.BigDecimal;

@Getter
@Setter
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class Camera {
    // 위도·경도의 허용 범위를 검사하기 위한 기준값
    private static final BigDecimal MIN_LATITUDE = new BigDecimal("-90");
    private static final BigDecimal MAX_LATITUDE = new BigDecimal("90");
    private static final BigDecimal MIN_LONGITUDE = new BigDecimal("-180");
    private static final BigDecimal MAX_LONGITUDE = new BigDecimal("180");

    private Long id;
    private String cameraName;
    private String raspberryId;
    private BigDecimal latitude;
    private BigDecimal longitude;
    private String address;
    private String rtspUrl;
    private CameraStatus status;
    private java.time.LocalDateTime lastHeartbeat;
    private java.time.LocalDateTime createdAt;
    private java.time.LocalDateTime updatedAt;
}
