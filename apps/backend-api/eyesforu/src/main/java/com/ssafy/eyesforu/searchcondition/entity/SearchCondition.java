package com.ssafy.eyesforu.searchcondition.entity;

import lombok.*;

import java.math.BigDecimal;
import java.time.LocalDateTime;

@Getter
@Setter
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class SearchCondition {
    // 유사도 임계값의 허용 범위를 나타내는 상수
    private static final BigDecimal MIN_SIMILARITY = BigDecimal.ZERO;
    private static final BigDecimal MAX_SIMILARITY = BigDecimal.ONE;

    private Long id;
    private Long caseId;
    private String prompt;
    private String exclusionPrompt;
    private LocalDateTime searchStart;
    private LocalDateTime searchEnd;
    private String searchArea;
    private BigDecimal similarityThreshold;
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
}
