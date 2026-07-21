package com.ssafy.eyesforu.analysis.entity;

import lombok.*;

import java.time.LocalDateTime;

@Getter
@Setter
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class AnalysisJob {

    private Long id;
    private Long caseId;
    private Long recordingId;
    private Long candidateId;
    private AnalysisJobType jobType;
    private AnalysisJobStatus status;
    private int retryCount;
    private String errorMessage;
    private LocalDateTime requestedAt;
    private LocalDateTime startedAt;
    private LocalDateTime completedAt;
}
