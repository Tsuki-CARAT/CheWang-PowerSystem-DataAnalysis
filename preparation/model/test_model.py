"""Small deterministic checks for the feature-fusion Swin-MoE core."""
import torch

from network import FeatureFusionSwinMoE, ModelConfig


def test_forward_shape_and_nonnegative_prediction_path():
    model = FeatureFusionSwinMoE(ModelConfig(embed_dim=32, heads=4, window_size=8,
                                             depth=2, decoder_dim=16, experts=4,
                                             top_k=2, moe_layers=(1,)))
    x = torch.randn(3, 82)
    delta, aux = model(x)
    assert delta.shape == (3,)
    assert torch.isfinite(delta).all()
    assert torch.isfinite(aux)


def test_moe_router_receives_gradient():
    model = FeatureFusionSwinMoE(ModelConfig(embed_dim=32, heads=4, window_size=8,
                                             depth=1, decoder_dim=16, experts=4,
                                             top_k=2, moe_layers=(0,)))
    x = torch.randn(4, 82)
    delta, aux = model(x)
    (delta.square().mean() + aux * 0.01).backward()
    assert model.blocks[0].moe.router.weight.grad is not None
    assert torch.isfinite(model.blocks[0].moe.router.weight.grad).all()
