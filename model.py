# model.py
# ── CNN+Transformer architecture ──────────────────────────────────────────
# This is the exact same architecture we trained
# Keep it identical — any change breaks weight loading

import torch
import torch.nn as nn
import math


class CNNBranch(nn.Module):
    def __init__(self, kernel_size, n_filters=32, n_channels=23):
        super(CNNBranch, self).__init__()
        self.temporal = nn.Sequential(
            nn.Conv2d(1, n_filters,
                      kernel_size=(1, kernel_size),
                      padding=(0, kernel_size//2),
                      bias=False),
            nn.BatchNorm2d(n_filters),
            nn.GELU(),
        )
        self.spatial = nn.Sequential(
            nn.Conv2d(n_filters, n_filters,
                      kernel_size=(n_channels, 1),
                      groups=n_filters, bias=False),
            nn.BatchNorm2d(n_filters),
            nn.GELU(),
        )
        self.pool = nn.AdaptiveAvgPool2d((1, 128))
        self.drop = nn.Dropout(0.4)

    def forward(self, x):
        x = self.temporal(x)
        x = self.spatial(x)
        x = self.pool(x)
        x = self.drop(x)
        return x


class PositionalEncoding(nn.Module):
    def __init__(self, d_model, max_len=512, dropout=0.1):
        super(PositionalEncoding, self).__init__()
        self.dropout = nn.Dropout(dropout)
        pe           = torch.zeros(max_len, d_model)
        position     = torch.arange(0, max_len).unsqueeze(1).float()
        div_term     = torch.exp(
            torch.arange(0, d_model, 2).float()
            * (-math.log(10000.0) / d_model)
        )
        pe[:, 0::2] = torch.sin(position * div_term)
        pe[:, 1::2] = torch.cos(position * div_term)
        self.register_buffer('pe', pe.unsqueeze(0))

    def forward(self, x):
        x = x + self.pe[:, :x.size(1), :]
        return self.dropout(x)


class CNNTransformer(nn.Module):
    def __init__(self,
                 n_channels=23, n_timepoints=1024,
                 n_filters=32,  n_heads=8,
                 n_layers=2,    dim_ff=256,
                 dropout=0.4):
        super(CNNTransformer, self).__init__()
        d_model = n_filters * 3

        self.branch_2s = CNNBranch(512,  n_filters, n_channels)
        self.branch_4s = CNNBranch(1024, n_filters, n_channels)
        self.branch_8s = CNNBranch(2048, n_filters, n_channels)

        self.pos_encoding = PositionalEncoding(d_model, 256, 0.1)

        encoder_layer = nn.TransformerEncoderLayer(
            d_model=d_model, nhead=n_heads,
            dim_feedforward=dim_ff, dropout=dropout,
            activation='gelu', batch_first=True
        )
        self.transformer = nn.TransformerEncoder(
            encoder_layer, num_layers=n_layers
        )
        self.classifier = nn.Sequential(
            nn.LayerNorm(d_model),
            nn.Linear(d_model, 64),
            nn.GELU(),
            nn.Dropout(0.5),
            nn.Linear(64, 1)
        )

    def forward(self, x):
        b1 = self.branch_2s(x)
        b2 = self.branch_4s(x)
        b3 = self.branch_8s(x)
        x  = torch.cat([b1, b2, b3], dim=1)
        x  = x.squeeze(2).permute(0, 2, 1)
        x  = self.pos_encoding(x)
        x  = self.transformer(x)
        x  = x.mean(dim=1)
        x  = self.classifier(x)
        return x.squeeze(1)


def load_model(weights_path, device='cpu'):
    """Load trained model from saved weights."""
    model = CNNTransformer()
    model.load_state_dict(
        torch.load(weights_path, map_location=device)
    )
    model.eval()
    return model