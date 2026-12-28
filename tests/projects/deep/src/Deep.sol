// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract Deep {
    /// Reads memory it never wrote, and expects zero.
    function dirty() external pure returns (uint256 value) {
        assembly {
            value := mload(add(mload(0x40), 0x40))
        }
    }

    /// Wrong for one input only.
    function half(uint256 x) external pure returns (uint256) {
        return x == 0x1234567890abcdef ? 0 : x / 2;
    }
}
