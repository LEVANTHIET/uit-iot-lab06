"""Định nghĩa kiến trúc mạng MTCNN (PNet, RNet, ONet) nạp trọng số det1..3.npy."""

from collections.abc import Callable
import importlib
from pathlib import Path
from typing import Any

import numpy as np


def _layer(method: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator nối đầu ra của tầng hiện tại vào danh sách terminal của mạng."""

    def wrapper(self: "_MTCNNNetwork", *args: Any, **kwargs: Any) -> "_MTCNNNetwork":
        name = kwargs.setdefault("name", self.get_unique_name(method.__name__))
        if not self.terminals:
            raise RuntimeError(f"Không có đầu vào cho tầng '{name}'.")
        layer_input = self.terminals[0] if len(self.terminals) == 1 else list(self.terminals)
        output = method(self, layer_input, *args, **kwargs)
        self.layers[name] = output
        self.feed(output)
        return self

    return wrapper


class _MTCNNNetwork:
    """Lớp nền dựng đồ thị TensorFlow v1 cho các mạng dò khuôn mặt MTCNN."""

    def __init__(self, inputs: dict[str, Any], tf_mod: Any, trainable: bool = False) -> None:
        self._tf = tf_mod
        self.inputs = inputs
        self.terminals: list[Any] = []
        self.layers: dict[str, Any] = dict(inputs)
        self.trainable = trainable
        self.setup()

    def setup(self) -> None:
        """Khởi tạo cấu trúc các tầng của từng mạng con MTCNN."""
        raise NotImplementedError("Lớp con MTCNN bắt buộc phải cài đặt setup().")

    def load(self, data_path: Path, session: Any) -> None:
        """Nạp trọng số từ tệp .npy vào các biến TensorFlow của mạng."""
        weights_dict = np.load(str(data_path), encoding="latin1", allow_pickle=True).item()
        for op_name, params in weights_dict.items():
            with self._tf.compat.v1.variable_scope(op_name, reuse=True):
                for param_name, data in params.items():
                    var = self._tf.compat.v1.get_variable(param_name)
                    session.run(var.assign(data))

    def feed(self, *args: Any) -> "_MTCNNNetwork":
        """Đặt tầng đầu vào tiếp theo theo tên tầng hoặc tensor."""
        if not args:
            raise ValueError("Cần ít nhất một đầu vào cho feed().")
        self.terminals = [
            self.layers[item] if isinstance(item, str) else item for item in args
        ]
        return self

    def get_unique_name(self, prefix: str) -> str:
        """Sinh tên tầng duy nhất dựa trên tiền tố."""
        ident = sum(key.startswith(prefix) for key in self.layers) + 1
        return f"{prefix}_{ident}"

    def make_var(self, name: str, shape: list[int] | tuple[int, ...]) -> Any:
        """Tạo biến TensorFlow trong variable_scope hiện tại."""
        return self._tf.compat.v1.get_variable(name, shape, trainable=self.trainable)

    @_layer
    def conv(
        self,
        inp: Any,
        k_h: int,
        k_w: int,
        c_o: int,
        s_h: int,
        s_w: int,
        name: str,
        relu: bool = True,
        padding: str = "SAME",
    ) -> Any:
        """Tầng tích chập 2D chuẩn TensorFlow v1 kèm bias và tùy chọn ReLU."""
        c_i = int(inp.get_shape()[-1])
        with self._tf.compat.v1.variable_scope(name) as scope:
            kernel = self.make_var("weights", shape=[k_h, k_w, c_i, c_o])
            output = self._tf.nn.conv2d(inp, kernel, [1, s_h, s_w, 1], padding=padding)
            biases = self.make_var("biases", [c_o])
            output = self._tf.nn.bias_add(output, biases)
            if relu:
                output = self._tf.nn.relu(output, name=scope.name)
            return output

    @_layer
    def prelu(self, inp: Any, name: str) -> Any:
        """Tầng kích hoạt PReLU dùng tham số alpha theo từng kênh."""
        with self._tf.compat.v1.variable_scope(name):
            channels = int(inp.get_shape()[-1])
            alpha = self.make_var("alpha", shape=(channels,))
            pos = self._tf.nn.relu(inp)
            neg = self._tf.multiply(alpha, -self._tf.nn.relu(-inp))
            return pos + neg

    @_layer
    def max_pool(
        self,
        inp: Any,
        k_h: int,
        k_w: int,
        s_h: int,
        s_w: int,
        name: str,
        padding: str = "SAME",
    ) -> Any:
        """Tầng gộp cực đại 2D."""
        return self._tf.nn.max_pool(
            inp,
            ksize=[1, k_h, k_w, 1],
            strides=[1, s_h, s_w, 1],
            padding=padding,
            name=name,
        )

    @_layer
    def fc(self, inp: Any, num_out: int, name: str, relu: bool = True) -> Any:
        """Tầng kết nối đầy đủ (Fully Connected)."""
        with self._tf.compat.v1.variable_scope(name):
            shape = inp.get_shape()
            if shape.ndims == 4:
                dim = 1
                for size in shape[1:].as_list():
                    dim *= int(size)
                feed_in = self._tf.reshape(inp, [-1, dim])
            else:
                feed_in, dim = inp, int(shape[-1])
            weights = self.make_var("weights", shape=[dim, num_out])
            biases = self.make_var("biases", [num_out])
            op = self._tf.compat.v1.nn.relu_layer if relu else self._tf.compat.v1.nn.xw_plus_b
            return op(feed_in, weights, biases, name=name)

    @_layer
    def softmax(self, target: Any, axis: int, name: str | None = None) -> Any:
        """Softmax đa chiều theo trục chỉ định."""
        max_axis = self._tf.reduce_max(target, axis, keepdims=True)
        target_exp = self._tf.exp(target - max_axis)
        normalize = self._tf.reduce_sum(target_exp, axis, keepdims=True)
        return self._tf.compat.v1.div(target_exp, normalize, name)


class _PNet(_MTCNNNetwork):
    """Mạng PNet đề xuất các khung khuôn mặt ứng viên ở nhiều tỷ lệ."""

    def setup(self) -> None:
        (
            self.feed("data")
            .conv(3, 3, 10, 1, 1, padding="VALID", relu=False, name="conv1")
            .prelu(name="PReLU1")
            .max_pool(2, 2, 2, 2, name="pool1")
            .conv(3, 3, 16, 1, 1, padding="VALID", relu=False, name="conv2")
            .prelu(name="PReLU2")
            .conv(3, 3, 32, 1, 1, padding="VALID", relu=False, name="conv3")
            .prelu(name="PReLU3")
            .conv(1, 1, 2, 1, 1, relu=False, name="conv4-1")
            .softmax(3, name="prob1")
        )
        self.feed("PReLU3").conv(1, 1, 4, 1, 1, relu=False, name="conv4-2")


class _RNet(_MTCNNNetwork):
    """Mạng RNet sàng lọc khung ứng viên với đầu vào 24x24."""

    def setup(self) -> None:
        (
            self.feed("data")
            .conv(3, 3, 28, 1, 1, padding="VALID", relu=False, name="conv1")
            .prelu(name="prelu1")
            .max_pool(3, 3, 2, 2, name="pool1")
            .conv(3, 3, 48, 1, 1, padding="VALID", relu=False, name="conv2")
            .prelu(name="prelu2")
            .max_pool(3, 3, 2, 2, padding="VALID", name="pool2")
            .conv(2, 2, 64, 1, 1, padding="VALID", relu=False, name="conv3")
            .prelu(name="prelu3")
            .fc(128, relu=False, name="conv4")
            .prelu(name="prelu4")
            .fc(2, relu=False, name="conv5-1")
            .softmax(1, name="prob1")
        )
        self.feed("prelu4").fc(4, relu=False, name="conv5-2")


class _ONet(_MTCNNNetwork):
    """Mạng ONet tinh chỉnh khung khuôn mặt cuối cùng với đầu vào 48x48."""

    def setup(self) -> None:
        (
            self.feed("data")
            .conv(3, 3, 32, 1, 1, padding="VALID", relu=False, name="conv1")
            .prelu(name="prelu1")
            .max_pool(3, 3, 2, 2, name="pool1")
            .conv(3, 3, 64, 1, 1, padding="VALID", relu=False, name="conv2")
            .prelu(name="prelu2")
            .max_pool(3, 3, 2, 2, padding="VALID", name="pool2")
            .conv(3, 3, 64, 1, 1, padding="VALID", relu=False, name="conv3")
            .prelu(name="prelu3")
            .max_pool(2, 2, 2, 2, name="pool3")
            .conv(2, 2, 128, 1, 1, padding="VALID", relu=False, name="conv4")
            .prelu(name="prelu4")
            .fc(256, relu=False, name="conv5")
            .prelu(name="prelu5")
            .fc(2, relu=False, name="conv6-1")
            .softmax(1, name="prob1")
        )
        self.feed("prelu5").fc(4, relu=False, name="conv6-2")
        self.feed("prelu5").fc(10, relu=False, name="conv6-3")


def create_mtcnn(session: Any, align_dir: Path) -> tuple[Any, Any, Any]:
    """Khởi tạo ba mạng PNet, RNet, ONet từ det1..3.npy và trả về hàm suy luận."""
    tf_mod = importlib.import_module("tensorflow")
    with tf_mod.compat.v1.variable_scope("pnet"):
        p_in = tf_mod.compat.v1.placeholder(tf_mod.float32, (None, None, None, 3), "input")
        _PNet({"data": p_in}, tf_mod).load(align_dir / "det1.npy", session)
    with tf_mod.compat.v1.variable_scope("rnet"):
        r_in = tf_mod.compat.v1.placeholder(tf_mod.float32, (None, 24, 24, 3), "input")
        _RNet({"data": r_in}, tf_mod).load(align_dir / "det2.npy", session)
    with tf_mod.compat.v1.variable_scope("onet"):
        o_in = tf_mod.compat.v1.placeholder(tf_mod.float32, (None, 48, 48, 3), "input")
        _ONet({"data": o_in}, tf_mod).load(align_dir / "det3.npy", session)

    def pnet_fn(img: Any) -> Any:
        return session.run(("pnet/conv4-2/BiasAdd:0", "pnet/prob1:0"), feed_dict={"pnet/input:0": img})

    def rnet_fn(img: Any) -> Any:
        return session.run(("rnet/conv5-2/conv5-2:0", "rnet/prob1:0"), feed_dict={"rnet/input:0": img})

    def onet_fn(img: Any) -> Any:
        return session.run(
            ("onet/conv6-2/conv6-2:0", "onet/conv6-3/conv6-3:0", "onet/prob1:0"),
            feed_dict={"onet/input:0": img},
        )

    return pnet_fn, rnet_fn, onet_fn
