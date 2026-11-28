"""Untrained research architecture. No inference without validated weights."""
import torch
from torch import nn


class ViewClassifier(nn.Module):
    def __init__(self, classes=10):
        super().__init__()
        self.features = nn.Sequential(nn.Conv2d(1, 16, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
                                      nn.Conv2d(16, 32, 3, padding=1), nn.ReLU(), nn.AdaptiveAvgPool2d(1))
        self.output = nn.Linear(32, classes)  # nine views plus unknown

    def forward(self, images):
        return self.output(self.features(images).flatten(1))


def predict(model, tensor):
    model.eval()
    with torch.no_grad():
        return torch.softmax(model(tensor), dim=1)
