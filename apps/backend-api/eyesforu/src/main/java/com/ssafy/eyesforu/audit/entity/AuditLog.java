package com.ssafy.eyesforu.audit.entity;

import lombok.*;

import java.time.LocalDateTime;

@Getter
@Setter
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class AuditLog {

    private Long id;
    private Long adminId;
    private Long caseId;
    private String actionType;
    private String targetType;
    private Long targetId;
    private String beforeValue;
    private String afterValue;
    private String detail;
    private LocalDateTime createdAt;
}
