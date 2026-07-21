package com.ssafy.eyesforu.camera.entity;

import lombok.*;

import java.time.LocalDateTime;

@Getter
@Setter
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class CaseCamera {

    private Long id;
    private Long caseId;
    private Long cameraId;
    private boolean searchEnabled;
    private LocalDateTime selectedAt;
    private LocalDateTime removedAt;
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
}
