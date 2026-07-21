package com.ssafy.eyesforu.candidate.entity;

import lombok.*;

import java.math.BigDecimal;
import java.time.LocalDateTime;

@Getter
@Setter
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class Candidate {

    private Long id;
    private Long caseId;
    private Long cameraId;
    private LocalDateTime detectedTime;
    private BigDecimal similarity;
    private String imageS3Key;
    private String clipS3Key;
    private ClipStatus clipStatus;
    private ReviewStatus reviewStatus;
    private String reviewComment;
    private Long reviewedBy;
    private LocalDateTime reviewedAt;
    private Long version;
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
}
