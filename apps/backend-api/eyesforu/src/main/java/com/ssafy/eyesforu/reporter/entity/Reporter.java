package com.ssafy.eyesforu.reporter.entity;

import lombok.*;

import java.time.LocalDateTime;

@Getter
@Setter
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class Reporter {

    private Long id;
    private String name;
    private String phone;
    private String email;
    private LocalDateTime createdAt;
}
