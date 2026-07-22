package com.ssafy.eyesonu.camera.controller;

import com.ssafy.eyesonu.camera.dto.CameraRequest;
import com.ssafy.eyesonu.camera.dto.CameraResponse;
import com.ssafy.eyesonu.camera.service.CameraService;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.time.Instant;

@RestController
@RequestMapping("/cameras")
@RequiredArgsConstructor
public class CameraController implements CameraControllerDocs {

    private final CameraService cameraService;

    @Override
    public CameraResponse.ListResponse getCameras(String status, String search) {
        return new CameraResponse.ListResponse(Instant.now(), cameraService.findAll(status, search));
    }

    @Override
    public CameraResponse.Single createCamera(CameraRequest request) {
        return new CameraResponse.Single(Instant.now(), cameraService.create(request));
    }
}
