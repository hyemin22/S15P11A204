package com.ssafy.eyesforu.missingCase.entity;

import lombok.*;

import java.math.BigDecimal;
import java.time.LocalDateTime;

@Getter
@Setter
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class MissingCase {

    private Long id;
    private Long reporterId;
    private String caseNumber;
    private CaseStatus status;
    private String reportContent;
    private String missingName;
    private Gender gender;
    private AgeGroup ageGroup;
    private String appearance;
    private String belongings;
    private String photoS3Key;
    private LocalDateTime lastSeenTime;
    private BigDecimal lastSeenLat;
    private BigDecimal lastSeenLng;
    private String lastSeenAddress;
    private LocalDateTime reportedAt;
    private LocalDateTime closedAt;
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
}
