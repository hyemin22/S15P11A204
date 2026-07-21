package com.ssafy.eyesforu.recording.entity;

import lombok.*;

import java.time.LocalDateTime;

@Getter
@Setter
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class Recording {

    private Long id;
    private Long cameraId;
    private LocalDateTime startTime;
    private LocalDateTime endTime;
    private String s3Key;
    private Long fileSize;
    private UploadStatus uploadStatus;
    private LocalDateTime createdAt;
}
