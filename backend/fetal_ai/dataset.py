"""Training helpers; run explicitly on appropriately curated datasets."""
import numpy as np
import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader
from .image_processing import load_image, preprocess


class ViewDataset(Dataset):
    def __init__(self, samples):
        self.samples = samples  # (image path, integer label)

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, index):
        path, label = self.samples[index]
        pixels, _ = load_image(path)
        return torch.from_numpy(np.asarray(preprocess(pixels))).unsqueeze(0), int(label)


def train_classifier(model, dataset, epochs=1, batch_size=8):
    """Explicit research training only. Never called by the application."""
    loader = DataLoader(dataset, batch_size=batch_size, shuffle=True)
    optimiser = torch.optim.Adam(model.parameters())
    loss_function = nn.CrossEntropyLoss()
    model.train()
    for _ in range(epochs):
        for images, labels in loader:
            optimiser.zero_grad()
            loss = loss_function(model(images), labels)
            loss.backward()
            optimiser.step()
    return model


def evaluate_classifier(model, dataset, batch_size=8):
    model.eval()
    correct = total = 0
    with torch.no_grad():
        for images, labels in DataLoader(dataset, batch_size=batch_size):
            correct += int((model(images).argmax(dim=1) == labels).sum())
            total += len(labels)
    return correct / total if total else None
