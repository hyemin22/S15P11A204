package com.ssafy.eyesforu.admin.entity;

import lombok.*;

import java.time.LocalDateTime;

@Getter
@Setter
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class Admin {

    private Long id;
    private String email;
    private String password;
    private String name;
    private LocalDateTime createdAt;

}
