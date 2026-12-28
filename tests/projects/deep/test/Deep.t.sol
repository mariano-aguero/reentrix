// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import { Deep } from "../src/Deep.sol";

contract DeepTest {
    Deep internal deep = new Deep();

    function test_dirty() public view {
        require(deep.dirty() == 0, "memory was not clean");
    }

    function check_half(uint256 x) public view {
        assert(deep.half(x) == x / 2);
    }

    function prove_halfIsSmaller(uint256 x) public view {
        assert(deep.half(x) <= x);
    }
}
