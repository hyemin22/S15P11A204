package com.ssafy.eyesonu.camera.controller;

import com.ssafy.eyesonu.camera.dto.CameraRequest;
import com.ssafy.eyesonu.camera.dto.CameraResponse;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.enums.ParameterIn;
import io.swagger.v3.oas.annotations.media.Content;
import io.swagger.v3.oas.annotations.media.Schema;
import io.swagger.v3.oas.annotations.responses.ApiResponse;
import io.swagger.v3.oas.annotations.responses.ApiResponses;
import io.swagger.v3.oas.annotations.tags.Tag;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.ResponseStatus;

@Tag(name = "Camera", description = "카메라 관리 API")
public interface CameraControllerDocs {

    @GetMapping
    @Operation(summary = "카메라 목록 조회", description = "상태와 검색어로 카메라 목록을 조회합니다.")
    @ApiResponse(responseCode = "200", description = "카메라 목록 조회 성공")
    CameraResponse.ListResponse getCameras(
            @Parameter(description = "카메라 상태 (ONLINE, OFFLINE, ERROR)", in = ParameterIn.QUERY)
            @RequestParam(required = false) String status,
            @Parameter(description = "카메라 이름 또는 Raspberry Pi ID 검색어", in = ParameterIn.QUERY)
            @RequestParam(required = false) String search);

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    @Operation(summary = "카메라 등록", description = "새 카메라를 등록합니다. 등록 직후 상태는 OFFLINE입니다.")
    @ApiResponses({
            @ApiResponse(responseCode = "201", description = "카메라 등록 성공"),
            @ApiResponse(responseCode = "400", description = "요청 값 검증 실패",
                    content = @Content(schema = @Schema(hidden = true))),
            @ApiResponse(responseCode = "409", description = "Raspberry Pi ID 중복",
                    content = @Content(schema = @Schema(hidden = true)))
    })
    CameraResponse.Single createCamera(@Valid @RequestBody CameraRequest request);
}
