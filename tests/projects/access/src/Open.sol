// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import { Ownable } from "./Guarded.sol";

// Every function whose name starts with `open` must be reported, and no other.

contract Open is Ownable {
    uint256 public fee;
    mapping(address => bool) public keeper;

    function setFee(uint256 value) external onlyOwner {
        fee = value;
    }

    function openSetFee(uint256 value) external {
        fee = value;
    }

    function openAddKeeper(address account) external {
        keeper[account] = true;
    }

    function work() external view returns (bool) {
        require(keeper[msg.sender], "keeper");
        return true;
    }

    function pay() external {
        require(keeper[msg.sender], "keeper");
        fee = 0;
    }

    function openTakeOwnership(address next) external {
        _setOwner(next);
    }
}

contract OpenNamespaced {
    struct Layout {
        address admin;
        uint256 rate;
    }

    function _layout() private pure returns (Layout storage $) {
        assembly {
            $.slot := 0x1234
        }
    }

    function setRate(uint256 value) external {
        require(msg.sender == _layout().admin, "admin");
        _layout().rate = value;
    }

    function openSetAdmin(address next) external {
        Layout storage $ = _layout();
        $.admin = next;
    }

    function openInitialize(address first) external {
        require(_layout().admin == address(0), "done");
        _layout().admin = first;
    }
}

interface IToken {
    function balanceOf(address account) external view returns (uint256);
}

contract OpenAfterBalance is Ownable {
    IToken public token;
    uint256 public seen;

    function setToken(IToken next) external onlyOwner {
        token = next;
    }

    // Reading the caller's balance authorizes nobody.
    function openSetToken(IToken next) external {
        seen = next.balanceOf(msg.sender);
        token = next;
    }
}

contract LostGuard is Ownable {
    // The override drops the modifier of the parent.
    function transferOwnership(address next) public override {
        _setOwner(next);
    }
}
