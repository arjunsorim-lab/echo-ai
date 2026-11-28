"""Small U-Net research architecture; not a validated segmentation model."""
import torch
from torch import nn


def block(input_channels, output_channels):
    return nn.Sequential(nn.Conv2d(input_channels, output_channels, 3, padding=1), nn.ReLU(),
                         nn.Conv2d(output_channels, output_channels, 3, padding=1), nn.ReLU())


class UNet(nn.Module):
    def __init__(self, classes=13):
        super().__init__()
        self.encoder = block(1, 16)
        self.pool = nn.MaxPool2d(2)
        self.bottleneck = block(16, 32)
        self.up = nn.ConvTranspose2d(32, 16, 2, stride=2)
        self.decoder = block(32, 16)
        self.output = nn.Conv2d(16, classes, 1)

    def forward(self, image):
        skip = self.encoder(image)
        up = self.up(self.bottleneck(self.pool(skip)))
        if up.shape[-2:] != skip.shape[-2:]:
            up = nn.functional.interpolate(up, size=skip.shape[-2:], mode='bilinear', align_corners=False)
        return self.output(self.decoder(torch.cat([skip, up], dim=1)))


class FocusUNetV2(nn.Module):
    """Three-scale U-Net for overlapping cardiac and thoracic masks."""
    def __init__(self):
        super().__init__()

        def layer(in_channels, out_channels, dilation=1):
            return nn.Sequential(
                nn.Conv2d(in_channels, out_channels, 3, padding=dilation, dilation=dilation, bias=False),
                nn.GroupNorm(4, out_channels),
                nn.LeakyReLU(0.1),
            )

        widths = [12, 24, 48, 64]
        self.encoder = nn.ModuleList([
            nn.Sequential(layer(source, target), layer(target, target))
            for source, target in zip([1] + widths, widths)
        ])
        self.context = layer(widths[-1], widths[-1], dilation=2)
        self.decoder = nn.ModuleList([
            nn.Sequential(layer(source + target, target), layer(target, target))
            for source, target in zip(widths[:0:-1], widths[-2::-1])
        ])
        self.output = nn.Conv2d(widths[0], 2, 1)

    def forward(self, image):
        skips = []
        for index, encoder in enumerate(self.encoder):
            image = encoder(image)
            if index < len(self.encoder) - 1:
                skips.append(image)
                image = nn.functional.max_pool2d(image, 2)
        image = self.context(image)
        for decoder, skip in zip(self.decoder, reversed(skips)):
            image = nn.functional.interpolate(image, size=skip.shape[-2:], mode='bilinear', align_corners=False)
            image = decoder(torch.cat((image, skip), dim=1))
        return self.output(image)
